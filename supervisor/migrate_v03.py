"""Explicit migration from the published v0.3.13 release into separate v2 control."""

from copy import deepcopy
from graphlib import TopologicalSorter, CycleError
from pathlib import Path
import hashlib
import html
import json
import os
import uuid

from supervisor import governance, project_contract, sprint_state

BASE_RELEASE = "v0.3.13"
BASE_CONTENT = "12ed13845aed4ec4eaa0a502a9a1d32be5ff4f9adc898ba7d256b4e19870e05f"


def _sha(path):
    h = hashlib.sha256()
    with Path(path).open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


def _ref(path):
    return {"path": str(Path(path).resolve(strict=True)), "sha256": _sha(path)}


def verify_release(root):
    """Verify exact released bytes before importing legacy executable modules."""
    root = Path(root).resolve(strict=True)
    manifest = project_contract.read_json(root / ".supervisor-release.json")
    encoded = json.dumps(manifest["files"], sort_keys=True, separators=(",", ":")).encode()
    if (manifest.get("version") != BASE_CONTENT
            or hashlib.sha256(encoded).hexdigest() != BASE_CONTENT):
        raise ValueError("Unsupported legacy release; use its pinned runtime or a reviewed converter")
    for name, expected in manifest["files"].items():
        path = root / name
        if (not path.resolve().is_relative_to(root) or path.is_symlink()
                or getattr(path, "is_junction", lambda: False)()
                or not path.is_file() or _sha(path) != expected):
            raise ValueError(f"Legacy released file differs: {name}")
    return root


def immutable(path, raw):
    """Publish operator-owned revision bytes once, preserving interrupted replay."""
    if path.exists():
        if path.read_bytes() != raw:
            raise ValueError("Immutable migration evidence differs")
        return
    temporary = path.with_name(path.name + "." + uuid.uuid4().hex + ".tmp")
    with temporary.open("xb") as stream:
        stream.write(raw)
        stream.flush()
        os.fsync(stream.fileno())
    temporary.replace(path)


def render(raw):
    contract = project_contract.validate_contract(json.loads(raw))
    if raw != project_contract.canonical_bytes(contract):
        raise ValueError("Review must render exact canonical bytes")
    digest = hashlib.sha256(raw).hexdigest()
    pretty = json.dumps(contract, ensure_ascii=False, indent=2)
    return ("<!doctype html><html><head><meta charset='utf-8'><title>Migration review</title></head>"
            "<body><h1>Review legacy migration</h1><p>Contract SHA-256: " + digest +
            "</p><pre>" + html.escape(pretty) + "</pre></body></html>").encode("utf-8")


def _plain_root(path, *, exists=True):
    path = Path(path).absolute()
    for part in (path, *path.parents):
        if part.is_symlink() or getattr(part, "is_junction", lambda: False)():
            raise ValueError("Linked migration path")
    return path.resolve(strict=exists)


def _disjoint(paths):
    for index, first in enumerate(paths):
        for second in paths[index + 1:]:
            if first == second or first.is_relative_to(second) or second.is_relative_to(first):
                raise ValueError("Migration source/control/destination overlap")


def _require_shared_source_lock(cfg):
    default = Path(os.environ.get("LOCALAPPDATA", Path.home() / ".local" / "share")) / "Supervisor" / "locks"
    actual = Path(cfg.get("ownership_lock_root", default)).resolve()
    if actual != default.resolve():
        raise ValueError("Legacy source uses a custom ownership lock root; review compatible v2 lock binding before transfer")


def _rollback_paths(destination):
    return (destination / "rollback-intent.json", destination / "rollback-receipt.json")


def _require_not_rolled_back(destination):
    if any(path.exists() for path in _rollback_paths(destination)):
        raise ValueError("Migration destination has a reviewed rollback; a new reviewed transfer is required")


def _inventory(root):
    result = {}
    for current, directories, files in os.walk(root, followlinks=False):
        for name in directories + files:
            path = Path(current) / name
            if path.is_symlink() or getattr(path, "is_junction", lambda: False)():
                raise ValueError("Legacy evidence contains a link")
        for name in files:
            path = Path(current) / name
            relative = path.relative_to(root).as_posix()
            if relative not in ("agency.lock", "migration-transfer.json"):
                result[relative] = _sha(path)
    return result


def _platforms(plan, definition):
    rid = definition["id"]
    named = list(definition.get("native_platforms", []))
    named += plan.get("live_requirements", {}).get(rid, [])
    guest = plan.get("guest_acceptance", {}).get(rid)
    if guest:
        named.append(guest)
    for check in plan.get("native_checks", []):
        if rid in check.get("requirements", []):
            named.append(check["platform"])
    targets = []
    for platform in dict.fromkeys(named):
        if platform == "web":
            targets.append({"platform": "any", "capability": "browser"})
        elif platform in ("windows", "linux", "macos", "android", "ios"):
            targets.append({"platform": platform, "capability": "native"})
        else:
            raise ValueError(f"Unsupported approved platform {platform} for {rid}")
    return targets or [{"platform": "any"}]


def _index_tasks(plan):
    tasks = {row["id"]: row for row in plan["tasks"]}
    definitions = {row["id"]: row for row in plan["requirements"]}
    if len(tasks) != len(plan["tasks"]) or len(definitions) != len(plan["requirements"]):
        raise ValueError("Ambiguous original IDs")
    order = list(
        TopologicalSorter({tid: row.get("dependencies", []) for tid, row in tasks.items()}).static_order()
    )
    if set(order) != set(tasks):
        raise ValueError("Unresolved original task dependency")
    return tasks, definitions, order


def _group_engineering(owners, definitions, order, tasks):
    if set(owners) != set(definitions):
        raise ValueError("Original requirements are not fully mapped")

    engineering = [tid for tid in order if not tasks[tid].get("verification_only")]
    if not engineering:
        raise ValueError("Legacy plan has no genuine implementation task; review mapping manually")
    group = {tid: tid for tid in engineering}
    return engineering, group


def _merge_tasks(merge, ids, group):
    merge([tid for tid in ids if tid in group])


def _check_dependencies(dependencies, group, tid):
    if not dependencies or any(dep not in group for dep in dependencies):
        raise ValueError(f"Verification task {tid} has no clear implementation owner")


def _add_outcome(ids, engineering, group, rid, outcome_groups):
    actual = [tid for tid in ids if tid in engineering]
    if actual:
        assigned = {group[tid] for tid in actual}
    else:
        assigned = {group[tid] for tid in ids}
    if len(assigned) != 1:
        raise ValueError(f"Review required for cross-group requirement {rid}")
    outcome_groups[rid] = assigned.pop()


def map_contract(plan, cfg, snapshot, context):
    """Map original requirements and genuine task dependencies without new AI tasks."""
    tasks, definitions, order = _index_tasks(plan)
    owners = {}
    for tid in order:
        task = tasks[tid]
        for rid in task["requirement_ids"]:
            if rid not in definitions:
                raise ValueError(f"Missing original requirement {rid}")
            owners.setdefault(rid, []).append(tid)
    engineering, group = _group_engineering(owners, definitions, order, tasks)

    def merge(ids):
        groups = {group[tid] for tid in ids}
        if len(groups) > 1:
            first = min(groups, key=order.index)
            for tid in group:
                if group[tid] in groups:
                    group[tid] = first

    for ids in owners.values():
        _merge_tasks(merge, ids, group)
    # Verification-only tasks derive their relevant implementation ancestry.
    for tid in order:
        if tid in group:
            continue
        dependencies = tasks[tid].get("dependencies", [])
        _check_dependencies(dependencies, group, tid)
        group[tid] = max((group[dep] for dep in dependencies), key=order.index)

    outcome_groups = {}
    for rid, ids in owners.items():
        _add_outcome(ids, engineering, group, rid, outcome_groups)
    groups = dict.fromkeys(group.values())
    dependencies = {gid: set() for gid in groups}
    for tid, task in tasks.items():
        gid = group[tid]
        dependencies[gid].update(group[dep] for dep in task.get("dependencies", []) if group[dep] != gid)
    try:
        group_order = list(TopologicalSorter(dependencies).static_order())
    except CycleError as exc:
        raise ValueError("Legacy split/verification grouping needs review") from exc

    roadmap, mappings, prerequisites = [], [], []
    used_ids = set(definitions)

    def map_requirements():
        for rid, definition in definitions.items():
            if outcome_groups[rid] != gid:
                continue
            criteria = []
            for index, target in enumerate(_platforms(plan, definition)):
                cid = rid
                if index:
                    cid = rid + ":target:" + str(index + 1)
                    while cid in used_ids:
                        cid += ":target"
                    used_ids.add(cid)
                criteria.append(
                    {"id": cid, "expected": definition["text"], "target": target, "checkpoint": "sprint"}
                )
            # Exact legacy wording, check definition/signature, derived ancestry,
            # and requirement status survive as reviewed mapping/context.
            outcomes.append({"id": rid, "outcome": definition["text"], "acceptance": criteria})
            mappings.append(
                {
                    "kind": "requirement",
                    "id": rid,
                    "definition": deepcopy(definition),
                    "definition_sha256": governance.digest(definition),
                    "sprint_id": gid,
                    "outcome_id": rid,
                    "criterion_ids": [row["id"] for row in criteria],
                    "check_sha256": governance.digest(plan["checks"][rid]),
                    "disposition": "pending_reobserve",
                    "reason": "Legacy receipts require compatible independent proof before live acceptance",
                }
            )
            reason = plan.get("acceptance_prerequisites", {}).get(rid, {}).get("reason")
            if reason:
                prerequisites.append({"reason": reason, "applies_to": [rid], "owner": "qa"})

    for gid in group_order:
        outcomes = []
        map_requirements()
        if not outcomes:
            raise ValueError(f"Implementation group {gid} has no unambiguous original outcome")
        roadmap.append({"id": gid, "goal": tasks[gid]["summary"],
                        "depends_on": [dep for dep in group_order if dep in dependencies[gid]], "outcomes": outcomes})
    for tid, row in tasks.items():
        mappings.append({"kind": "task", "id": tid, "definition": deepcopy(row),
                         "definition_sha256": governance.digest(row), "sprint_id": group[tid],
                         "outcome_ids": row["requirement_ids"],
                         "disposition": "historical_only" if row.get("verification_only") else "pending_implementation",
                         "reason": "Verification folded into original criterion targets" if row.get("verification_only")
                                   else "Implementation lineage retained"})
    for check in cfg.get("protected_suite", {}).get("checks", []):
        mappings.append({"kind": "protected_check", "id": governance.digest(check),
                         "definition_sha256": governance.digest(check), "definition": deepcopy(check),
                         "disposition": "pending_reobserve", "reason": "Original protected check remains mandatory"})
    contract = project_contract.validate_contract({
        "schema_version": 1,
        "project": {"name": Path(cfg["source_root"]).name, "mode": "existing",
                    "root": cfg["source_root"], "current_state": "Migrated stopped legacy checkpoint.",
                    "checkpoint": {"kind": BASE_RELEASE, "identity": snapshot["source_id"]}},
        "objective": plan["brief"], "roadmap": roadmap,
        "authority": {"local_execution": True, "editable_paths": plan.get("editable_scope", ["."]),
                      "excluded_paths": cfg.get("source_excludes", [])},
        "context": context,
        "constraints": ["Preserve original protected checks, approved behavior, platform requirements, and task dependencies from the pinned legacy approval."],
        "prerequisites": prerequisites,
    })
    return contract, mappings


def _locked_inputs(agency, cfg):
    import approved_plan
    import migrate_state
    import governance as legacy_governance

    root = _plain_root(cfg["state_dir"])
    if not cfg.get("approved_plan"):
        raise ValueError("Legacy profile lacks an independently verifiable approved plan")
    approved_plan.verify_profile(cfg)
    state = migrate_state.check_quiescent(root)
    agency.require_quiescent_recovery(root, state, "migration")
    if agency.control(root) != "stop" or state["status"] == "running":
        raise ValueError("Stop legacy runtime and reconcile before migration")
    if state.get("policy_pending") or state.get("yield_sha256"):
        raise ValueError("Legacy pending policy or control transfer remains unresolved")
    if cfg.get("native_qa") and (root / "native-qa/native.sqlite").is_file():
        from native_qa.integration import manager, policy
        from native_qa import capacity
        owned = manager(root, policy(cfg), readonly=True)
        if owned.status()["leases"] or capacity.owned(owned.root):
            raise ValueError("Reconcile outstanding native provider ownership before migration")
    snapshot = agency.snapshot(cfg)
    checkpoint = state.get("checkpoint")
    if not checkpoint or any(snapshot[key] != checkpoint[key]
                             for key in ("source_id", "tree_id", "candidate_id")):
        raise ValueError("Legacy source no longer matches stopped checkpoint")
    inventory = _inventory(root)
    events = legacy_governance.read_events(root)
    plan = project_contract.read_json(cfg["approved_plan"]["path"])
    return state, snapshot, inventory, events, plan


def _context(cfg):
    refs = []
    for key, path in (
        ("legacy approved plan and exact original definitions", cfg["approved_plan"]["path"]),
        ("legacy compiled task definitions", cfg["tasks_file"]),
        ("legacy compiled requirements", cfg["requirements_file"]),
    ):
        refs.append({**_ref(path), "purpose": key, "kind": "prior_evidence"})
    delegation = cfg["approved_plan"].get("delegation")
    if delegation:
        refs.append({**_ref(delegation["path"]), "purpose": "Original approval receipt", "kind": "prior_evidence"})
    return refs


def verify_native_index(path, cfg, snapshot, plan, agency):
    """Reopen an explicitly supplied legacy native index with its pinned verifier.

    The index is evidence for review only. It never supplies a v2 assignment or
    bypasses independent acceptance of the migrated candidate.
    """
    import qa_coverage
    import qa_oversight
    legacy_root = Path(agency.__file__).resolve().parents[1]
    verify_release(legacy_root)
    if Path(qa_coverage.__file__).resolve() != legacy_root / "supervisor" / "qa_coverage.py":
        raise ValueError("Legacy QA verifier is not from the pinned release")
    path = _plain_root(path)
    bundle = project_contract.read_json(path)
    if bundle["origin_release"] != str(legacy_root):
        raise ValueError("Legacy native origin release differs")
    origin_profile = _plain_root(bundle["profile_ref"])
    origin_cfg = agency.config_from(origin_profile)
    if (origin_cfg.get("native_qa") != cfg.get("native_qa") or
            origin_cfg.get("source_root") != cfg.get("source_root")):
        raise ValueError("Legacy native origin profile differs")
    candidate = {k: snapshot[k] for k in ("source_id", "tree_id", "candidate_id")}
    if bundle["candidate"] != candidate:
        raise ValueError("Legacy native candidate differs")
    origin_cfg["state_dir"] = str(path.parent)
    definitions = {row["id"]: row for row in plan["requirements"]}
    index = qa_coverage.functional_index(origin_cfg, candidate, definitions, path.parent,
                                         qa_oversight.review_gate(origin_cfg), bundle["rows"])
    index_path = path.parent / "legacy-functional-index.json"
    if project_contract.read_json(index_path) != index:
        raise ValueError("Legacy native index differs from independently verified evidence")
    refs = [_ref(path), _ref(index_path)]
    for entry in index["requirements"].values():
        for proof in entry["proofs"].values():
            refs.extend((_ref(proof["result"]), _ref(proof["source"])))
    return {"release_content": BASE_CONTENT, "candidate": candidate,
            "references": list({r["path"]: r for r in refs}.values()),
            "requirements": {rid: entry["definition"] for rid, entry in index["requirements"].items()},
            "disposition": "verified_legacy_evidence_requires_target_review"}


def inspect(profile, destination, agency, *, native_index=None):
    """Write only review artifacts under a distinct operator-owned destination."""
    profile, destination = _plain_root(profile), _plain_root(destination, exists=False)
    _require_not_rolled_back(destination)
    cfg = agency.config_from(profile)
    _require_shared_source_lock(cfg)
    source, root = _plain_root(cfg["source_root"]), _plain_root(cfg["state_dir"])
    _disjoint([source, root, destination])
    if destination == profile or profile.is_relative_to(destination):
        raise ValueError("Migration destination overlaps original profile")
    with agency.ownership(cfg, root):
        previous = root / "migration-transfer.json"
        if previous.exists():
            transfer = project_contract.read_json(previous)
            if transfer.get("status") == "rolled_back":
                raise ValueError("Previous source transfer has a reviewed rollback; a new ownership decision is required")
            if transfer.get("destination") != str(destination):
                raise ValueError("Legacy source already transferred to a different project")
        state, snapshot, inventory, events, plan = _locked_inputs(agency, cfg)
        contract, mappings = map_contract(plan, cfg, snapshot, _context(cfg))
        raw = project_contract.canonical_bytes(contract)
        digest = hashlib.sha256(raw).hexdigest()
        review = render(raw)
        report = {"schema_version": 1, "release": BASE_RELEASE, "release_content": BASE_CONTENT,
                  "legacy_profile": _ref(profile), "legacy_state": _ref(root / "state.json"),
                  "legacy_root": str(root), "destination": str(destination), "source_identity": snapshot,
                  "inventory": inventory, "inventory_sha256": governance.digest(inventory),
                  "events_sha256": governance.digest(events),
                  "contract_sha256": digest, "review_sha256": hashlib.sha256(review).hexdigest(),
                  "mapping": mappings, "unresolved": deepcopy(state.get("task_blocks", {})),
                  "retention": "Legacy control and historical evidence remain at their original paths; preserve them unchanged.",
                  "status": "review_pending"}
        if native_index is not None:
            report["legacy_native_evidence"] = verify_native_index(native_index, cfg, snapshot, plan, agency)
            # Bind reviewed evidence to the exact approved contract bytes.
            contract["context"].append({**_ref(native_index), "purpose": "Reviewed legacy native evidence",
                                        "kind": "prior_evidence"})
            raw = project_contract.canonical_bytes(contract)
            digest = hashlib.sha256(raw).hexdigest()
            review = render(raw)
            report["contract_sha256"] = digest
            report["review_sha256"] = hashlib.sha256(review).hexdigest()
        if _inventory(root) != inventory:
            raise ValueError("Legacy evidence changed during migration review")
        destination.mkdir(parents=True, exist_ok=True)
        immutable(destination / "contract.json", raw)
        immutable(destination / "context-manifest.json", governance.canonical(contract["context"]))
        immutable(destination / "review.html", review)
        immutable(destination / "migration-review.json", governance.canonical(report))
        return report


def migrate(profile, destination, approved_hash, agency, *, transfer_ownership, legacy_service_stopped):
    """Initialize a separate stopped v2 profile under the legacy source lock."""
    from supervisor.sprint_runtime import profile_inputs, seal_snapshot
    profile, destination = _plain_root(profile), _plain_root(destination)
    if not transfer_ownership or not legacy_service_stopped:
        raise ValueError("Explicit reviewed transfer and stopped legacy service confirmation required")
    report = project_contract.read_json(destination / "migration-review.json")
    contract_path = destination / "contract.json"
    contract = project_contract.read_json(contract_path)

    def validate_approval(report, contract_path, contract):
        if (
            approved_hash != report["contract_sha256"]
            or approved_hash != _sha(contract_path)
            or approved_hash != project_contract.contract_sha256(contract)
            or _sha(destination / "review.html") != report["review_sha256"]
        ):
            raise ValueError("Approval does not match exact rendered migration review")
        if report["legacy_profile"] != _ref(profile) or report["destination"] != str(destination):
            raise ValueError("Reviewed profile or migration destination changed")

    validate_approval(report, contract_path, contract)
    _require_not_rolled_back(destination)
    cfg = agency.config_from(profile)
    _require_shared_source_lock(cfg)
    source, root = _plain_root(cfg["source_root"]), _plain_root(cfg["state_dir"])
    _disjoint([source, root, destination])

    def initialize_state():
        if not state_path.exists():
            state = sprint_state.initialize(
                contract, project_id, _ref(approval_path), checkpoint, snapshot.get("git_modes")
            )
            state["status"] = "stopped"
            # Old acceptance is implementation history only: no fabricated v2
            # independent receipts. Pending native and protected gates stay explicit.
            for row in mappings:
                if row["kind"] != "requirement":
                    continue
                sprint = state["sprints"][row["sprint_id"]]
                if row["id"] in (legacy_state.get("queue") or {}).get("implemented_requirements", []):
                    sprint["outcome_dispositions"][row["id"]] = "implemented"
            sprint_state.commit(state_path, state, -1)
        else:
            existing = sprint_state.load(state_path)
            if (
                existing["approval_ref"] != _ref(approval_path)
                or existing["status"] != "stopped"
                or existing["active"]
                or existing["checkpoint"] != checkpoint
            ):
                raise ValueError(
                    "Existing migration destination is no longer the stopped imported checkpoint"
                )

    with agency.ownership(cfg, root):
        legacy_state, snapshot, inventory, events, plan = _locked_inputs(agency, cfg)
        if (report["source_identity"] != snapshot or report["inventory"] != inventory
                or report["events_sha256"] != governance.digest(events)):
            raise ValueError("Legacy checkpoint/evidence changed after migration review")
        expected, mappings = map_contract(plan, cfg, snapshot, _context(cfg))
        if "legacy_native_evidence" in report:
            evidence = report["legacy_native_evidence"]
            native_index = evidence["references"][0]
            if (_ref(native_index["path"]) != native_index or
                    verify_native_index(native_index["path"], cfg, snapshot, plan, agency) != evidence):
                raise ValueError("Reviewed legacy native evidence changed")
            expected["context"].append({**native_index, "purpose": "Reviewed legacy native evidence",
                                        "kind": "prior_evidence"})
        if project_contract.contract_sha256(expected) != approved_hash or mappings != report["mapping"]:
            raise ValueError("Migration mapping or original authority changed")

        marker = root / "migration-transfer.json"
        project_id = str(uuid.uuid5(uuid.NAMESPACE_URL, str(destination) + approved_hash))
        transfer = {
            "schema_version": 1, "legacy_profile": report["legacy_profile"], "legacy_state": report["legacy_state"],
            "source_identity": snapshot, "destination": str(destination), "project_id": project_id,
            "contract_sha256": approved_hash, "legacy_service_stopped": True, "authorized_by": "local-operator",
        }
        if marker.exists() and project_contract.read_json(marker) != transfer:
            raise ValueError("Legacy source already transferred to a different project")
        approval_path = destination / "approval.json"
        approval = {
            "schema_version": 1, "intake_id": project_id, "project_id": project_id,
            "contract_sha256": approved_hash, "review_sha256": report["review_sha256"],
            "source_root": str(source), "source_id": snapshot["source_id"],
            "context_manifest_sha256": governance.digest(contract["context"]),
            "approved_at": governance.utc(), "approved_by": "local-operator", "request_id": project_id,
        }
        if approval_path.exists():
            prior = project_contract.read_json(approval_path)
            approval["approved_at"] = prior["approved_at"]
        project_contract.validate_message("approval_receipt", approval)
        immutable(approval_path, governance.canonical(approval))
        new_root = destination / "state"
        new_profile = {
            "profile_version": 2, "project_id": project_id, "source_root": str(source),
            "state_dir": str(new_root), "contract": _ref(contract_path), "approval": _ref(approval_path),
            "enabled": True, "protected_codex_permissions": True,
            "source_exclusions": cfg.get("source_excludes", []),
        }
        for key in ("toolchain_root", "execution_worker", "project_qa", "protected_suite", "native_qa",
                    "operation_budgets"):
            if key in cfg:
                new_profile[key] = deepcopy(cfg[key])
        profile_inputs(new_profile, verify_migration=False)
        new_root.mkdir(exist_ok=True)
        checkpoint_path = new_root / "initial-candidate.json"
        if checkpoint_path.exists() and project_contract.read_json(checkpoint_path) != snapshot:
            raise ValueError("Interrupted migration checkpoint differs")
        checkpoint = seal_snapshot(snapshot, checkpoint_path)
        receipt = {
            "schema_version": 1, "project_id": project_id, "legacy_profile": report["legacy_profile"],
            "legacy_state": report["legacy_state"], "contract_sha256": approved_hash,
            "approval_ref": _ref(approval_path), "source_identity": checkpoint,
            "mapping": mappings,
            "evidence": [{"path": str(root / name), "sha256": value, "disposition": "historical_only"}
                         for name, value in inventory.items()],
            "unresolved": [{"id": key, "details": value} for key, value in report["unresolved"].items()],
            "migrated_at": approval["approved_at"],
        }
        project_contract.validate_message("migration_receipt", receipt)
        state_path = new_root / "state.json"
        initialize_state()
        governance.atomic(new_root / "control.json", {"signal": "stop", "at": approval["approved_at"]})
        immutable(destination / "migration-receipt.json", governance.canonical(receipt))
        if _inventory(root) != inventory:
            raise ValueError("Legacy evidence changed during migration")
        # The older runtime does not recognize this marker. Explicit transfer
        # records operator responsibility to leave its service stopped.
        if not marker.exists():
            governance.atomic(marker, transfer)
        immutable(destination / "project.json", governance.canonical(new_profile))
        return validate(destination, agency)


def verify_migration_ownership(profile):
    """Check a published migration's retained original owner before v2 dispatch.

    Called under the source ownership lock by the coordinator, and read-only
    for status. Existing v0.3.13 migration receipts need no additional profile
    field: their canonical contract and sibling review identify the transfer.
    """
    destination = Path(profile["contract"]["path"]).parent.resolve()
    receipt_path = destination / "migration-receipt.json"
    review_path = destination / "migration-review.json"
    contract = project_contract.read_json(profile["contract"]["path"])
    prior_checkpoint = contract["project"].get("checkpoint", {})
    if not (receipt_path.exists() or review_path.exists() or prior_checkpoint.get("kind") == BASE_RELEASE):
        return True
    _require_not_rolled_back(destination)
    receipt = project_contract.validate_message("migration_receipt", project_contract.read_json(_plain_root(receipt_path)))
    report = project_contract.read_json(_plain_root(review_path))
    if (receipt["project_id"] != profile["project_id"]
            or receipt["contract_sha256"] != profile["contract"]["sha256"]
            or receipt["contract_sha256"] != project_contract.contract_sha256(contract)
            or receipt["approval_ref"] != profile["approval"]
            or receipt["mapping"] != report["mapping"]
            or report["destination"] != str(destination)
            or report["contract_sha256"] != receipt["contract_sha256"]
            or report["legacy_profile"] != receipt["legacy_profile"]
            or report["legacy_state"] != receipt["legacy_state"]):
        raise ValueError("Published migration review and receipt do not match this profile")
    old_profile = _plain_root(receipt["legacy_profile"]["path"])
    legacy_root = _plain_root(report["legacy_root"])
    old_state = legacy_root / "state.json"
    if (_ref(old_profile) != receipt["legacy_profile"] or _ref(old_state) != receipt["legacy_state"]
            or project_contract.read_json(_plain_root(legacy_root / "control.json")).get("signal") != "stop"):
        raise ValueError("Original legacy owner or stopped checkpoint changed")
    marker = project_contract.read_json(_plain_root(legacy_root / "migration-transfer.json"))
    expected = {
        "schema_version": 1, "legacy_profile": receipt["legacy_profile"], "legacy_state": receipt["legacy_state"],
        "source_identity": report["source_identity"], "destination": str(destination),
        "project_id": profile["project_id"], "contract_sha256": receipt["contract_sha256"],
        "legacy_service_stopped": True, "authorized_by": "local-operator",
    }
    if marker != expected:
        raise ValueError("Legacy source ownership transfer differs or is no longer active")
    return True


def _verify_rollback_state(profile, receipt, snapshot, agency):
    from supervisor.sprint_runtime import snapshot_for
    root = _plain_root(profile["state_dir"])
    state = sprint_state.load(root / "state.json")
    if (state["status"] != "stopped" or state["cycle"] != 0 or state["generation"] != 0
            or state["active"] or state["pending_operation"] or state["blocker"]
            or state["active_sprint_id"] or state["reconciliation_required"] or state["processed_results"]
            or state["completion"] or any(sprint["assignments"] for sprint in state["sprints"].values())
            or state["approval_ref"] != receipt["approval_ref"]
            or state["checkpoint"] != receipt["source_identity"]
            or not agency.same_tree(snapshot, snapshot_for(state["checkpoint"]))
            or agency.control(root) != "stop"):
        raise ValueError("Rollback requires the untouched, stopped, never-dispatched imported checkpoint")
    if (agency.pending_worker_records(root) or any((root / "runs").glob("*"))
            or (root / "native-qa/native.sqlite").exists() or (root / "lifecycle.sqlite").exists()):
        raise ValueError("Rollback requires no ordinary worker, provider or lifecycle effects")
    return state


def _rollback_summary(destination, receipt):
    return {"status": "rolled_back", "project": str(destination / "project.json"),
            "rollback_receipt": str(destination / "rollback-receipt.json"),
            "contract_sha256": receipt["contract_sha256"]}


def rollback(profile, destination, approved_hash, agency, *, acknowledge_ownership):
    """Return a reviewed never-dispatched transfer to its original stopped owner."""
    if not acknowledge_ownership:
        raise ValueError("Explicit ownership return acknowledgment required")
    profile, destination = _plain_root(profile), _plain_root(destination)
    report = project_contract.read_json(destination / "migration-review.json")
    receipt = project_contract.validate_message("migration_receipt", project_contract.read_json(destination / "migration-receipt.json"))
    contract_path = destination / "contract.json"
    contract = project_contract.read_json(contract_path)

    def approval_mismatch(report, receipt, contract_path, contract):
        return (
            approved_hash != report["contract_sha256"]
            or approved_hash != receipt["contract_sha256"]
            or approved_hash != _sha(contract_path)
            or approved_hash != project_contract.contract_sha256(contract)
            or _sha(destination / "review.html") != report["review_sha256"]
            or report["legacy_profile"] != _ref(profile)
            or report["destination"] != str(destination)
            or receipt["mapping"] != report["mapping"]
            or receipt["legacy_profile"] != report["legacy_profile"]
            or receipt["legacy_state"] != report["legacy_state"]
        )

    if (approval_mismatch(report, receipt, contract_path, contract)):
        raise ValueError("Rollback requires the exact original reviewed contract and migration receipt")
    cfg = agency.config_from(profile)
    _require_shared_source_lock(cfg)
    source, old_root = _plain_root(cfg["source_root"]), _plain_root(cfg["state_dir"])
    _disjoint([source, old_root, destination])
    if str(old_root) != report["legacy_root"]:
        raise ValueError("Reviewed legacy control root changed")
    intent_path, rollback_path = _rollback_paths(destination)
    marker_path = old_root / "migration-transfer.json"
    original_transfer_path = destination / "rollback-original-transfer.json"
    new_profile_path = destination / "project.json"

    def receipt_mismatch():
        return (
            intent["project_id"] != receipt["project_id"]
            or intent["contract_sha256"] != approved_hash
            or intent["migration_receipt"] != _ref(destination / "migration-receipt.json")
            or intent["original_transfer"] != _ref(original_transfer_path)
            or project_contract.read_json(original_transfer_path) != expected_marker
            or intent["state"] != _ref(destination / "state/state.json")
            or intent["source_identity"] != state["checkpoint"]
            or intent["inventory_sha256"] != report["inventory_sha256"]
            or intent["enabled_profile_sha256"] != enabled_sha
            or intent["disabled_profile_sha256"] != disabled_sha
        )

    with agency.ownership(cfg, old_root):
        legacy_state, snapshot, inventory, events, plan = _locked_inputs(agency, cfg)
        if (snapshot != report["source_identity"] or inventory != report["inventory"]
                or governance.digest(events) != report["events_sha256"]):
            raise ValueError("Original stopped checkpoint or retained inventory changed; rollback refused")
        new_profile = project_contract.read_json(new_profile_path)
        if (new_profile["project_id"] != receipt["project_id"]
                or new_profile["contract"] != _ref(contract_path)
                or new_profile["approval"] != receipt["approval_ref"]
                or _ref(new_profile["approval"]["path"]) != receipt["approval_ref"]
                or Path(new_profile["source_root"]).resolve() != source
                or Path(new_profile["state_dir"]).resolve() != destination / "state"):
            raise ValueError("Imported profile identity changed")
        state = _verify_rollback_state(new_profile, receipt, snapshot, agency)

        expected_marker = {
            "schema_version": 1, "legacy_profile": report["legacy_profile"], "legacy_state": report["legacy_state"],
            "source_identity": snapshot, "destination": str(destination), "project_id": receipt["project_id"],
            "contract_sha256": approved_hash, "legacy_service_stopped": True, "authorized_by": "local-operator",
        }
        marker = project_contract.read_json(marker_path)
        enabled = dict(new_profile, enabled=True)
        disabled = dict(new_profile, enabled=False)
        enabled_sha = hashlib.sha256(governance.canonical(enabled)).hexdigest()
        disabled_sha = hashlib.sha256(governance.canonical(disabled) + b"\n").hexdigest()
        if not intent_path.exists():
            if marker != expected_marker or new_profile["enabled"] is not True or _sha(new_profile_path) != enabled_sha:
                raise ValueError("Migration is not an active original transfer")
            immutable(original_transfer_path, marker_path.read_bytes())
            intent = {
                "schema_version": 1, "project_id": receipt["project_id"], "contract_sha256": approved_hash,
                "migration_receipt": _ref(destination / "migration-receipt.json"),
                "original_transfer": _ref(original_transfer_path), "state": _ref(destination / "state/state.json"),
                "enabled_profile_sha256": enabled_sha, "disabled_profile_sha256": disabled_sha,
                "inventory_sha256": report["inventory_sha256"], "source_identity": receipt["source_identity"],
                "authorized_by": "local-operator", "requested_at": governance.utc(),
            }
            immutable(intent_path, governance.canonical(intent))
        else:
            intent = project_contract.read_json(intent_path)
        if (receipt_mismatch()):
            raise ValueError("Interrupted rollback intent differs from the original transfer")
        # Fail-safe intermediate state: once an intent exists core execution
        # refuses this profile; disable durably before releasing old ownership.
        current_sha = _sha(new_profile_path)
        if new_profile["enabled"] is True and current_sha == enabled_sha:
            governance.atomic(new_profile_path, disabled)
        elif new_profile["enabled"] is not False or current_sha != disabled_sha:
            raise ValueError("Imported profile changed during rollback")
        if _sha(new_profile_path) != disabled_sha:
            raise ValueError("Durable profile disable failed")
        rollback_receipt = {
            "schema_version": 1, "status": "rolled_back", "project_id": receipt["project_id"],
            "contract_sha256": approved_hash, "intent": _ref(intent_path),
            "original_transfer": intent["original_transfer"], "disabled_profile": _ref(new_profile_path),
            "state": intent["state"], "source_identity": state["checkpoint"],
            "legacy_profile": report["legacy_profile"], "legacy_state": report["legacy_state"],
            "authorized_by": "local-operator", "rolled_back_at": intent["requested_at"],
        }
        immutable(rollback_path, governance.canonical(rollback_receipt))
        finalized_marker = {**expected_marker, "status": "rolled_back", "rollback_receipt": _ref(rollback_path)}
        if marker == expected_marker:
            governance.atomic(marker_path, finalized_marker)
        elif marker != finalized_marker:
            raise ValueError("Original transfer marker changed during rollback")
        return _rollback_summary(destination, rollback_receipt)


def validate(destination, agency):
    destination = _plain_root(destination)
    report = project_contract.read_json(destination / "migration-review.json")
    receipt = project_contract.validate_message("migration_receipt", project_contract.read_json(destination / "migration-receipt.json"))
    profile = project_contract.read_json(destination / "project.json")
    intent_path, rollback_path = _rollback_paths(destination)
    if intent_path.exists():
        if not rollback_path.exists():
            return {"status": "rollback_pending", "project": str(destination / "project.json"),
                    "reason": "Reviewed rollback must finish before dispatch"}
        rollback_receipt = project_contract.read_json(rollback_path)
        marker = project_contract.read_json(Path(report["legacy_root"]) / "migration-transfer.json")
        if (profile["enabled"] is not False or rollback_receipt["disabled_profile"] != _ref(destination / "project.json")
                or rollback_receipt["intent"] != _ref(intent_path)
                or rollback_receipt["original_transfer"] != _ref(destination / "rollback-original-transfer.json")
                or rollback_receipt["state"] != _ref(destination / "state/state.json")
                or rollback_receipt["contract_sha256"] != receipt["contract_sha256"]
                or marker.get("status") != "rolled_back" or marker.get("rollback_receipt") != _ref(rollback_path)):
            return {"status": "rollback_pending", "project": str(destination / "project.json"),
                    "reason": "Reviewed rollback receipt or transfer marker needs reconciliation"}
        return _rollback_summary(destination, rollback_receipt)
    from supervisor.sprint_runtime import profile_inputs, snapshot_for
    contract, approval = profile_inputs(profile)
    verify_migration_ownership(profile)
    state = sprint_state.load(Path(profile["state_dir"]) / "state.json")
    legacy_root = Path(report["legacy_root"])
    marker = project_contract.read_json(legacy_root / "migration-transfer.json")
    if (marker["project_id"] != profile["project_id"] or marker["contract_sha256"] != receipt["contract_sha256"]
            or marker["destination"] != str(destination)):
        raise ValueError("Legacy ownership transfer differs")
    if (_inventory(legacy_root) != report["inventory"]
            or receipt["mapping"] != report["mapping"]
            or receipt["contract_sha256"] != project_contract.contract_sha256(contract)):
        raise ValueError("Original review/evidence mapping changed")
    if state["approval_ref"] != receipt["approval_ref"] or state["active"]:
        raise ValueError("Migration state ownership or approval mismatch")
    cfg = agency.config_from(Path(report["legacy_profile"]["path"]))
    actual = agency.snapshot(cfg)
    checkpoint = snapshot_for(state["checkpoint"])
    if not agency.same_tree(actual, checkpoint):
        raise ValueError("Live source differs from current migrated checkpoint")
    return {"status": "stopped" if state["status"] == "stopped" else state["status"],
            "project": str(destination / "project.json"), "migration": str(destination / "migration-receipt.json"),
            "contract_sha256": receipt["contract_sha256"], "mapping_count": len(receipt["mapping"])}
