"""Switch a quiescent profile to a separately approved compiled plan."""
import argparse
import hashlib
import json
from pathlib import Path
import sys
import uuid

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "supervisor"))
import agency
import approved_plan
import project_runner


def validate_remaining_split(previous, incoming, task_id):
    """Authorize only a structural split of one unfinished task contract."""
    if {k: v for k, v in previous.items() if k != "tasks"} != {
            k: v for k, v in incoming.items() if k != "tasks"}:
        raise ValueError("A remaining split cannot change milestone or checks")
    old = {t["id"]: t for t in previous["tasks"]}
    new = {t["id"]: t for t in incoming["tasks"]}
    if task_id not in old or task_id in new:
        raise ValueError("Split must replace the original task")
    parent = old[task_id]
    children = [t for tid, t in new.items() if tid not in old]
    if len(children) < 2 or set(old) - set(new) != {task_id}:
        raise ValueError("Split must introduce at least two tasks")
    if set().union(*(set(t["requirement_ids"]) for t in children)) != set(parent["requirement_ids"]):
        raise ValueError("Split must retain exactly the original requirements")
    for child in children:
        if child.get("scope") != parent.get("scope"):
            raise ValueError("Split must preserve authorized scope")
        if set(child.get("dependencies", [])) - set(parent.get("dependencies", [])) - {
                t["id"] for t in children}:
            raise ValueError("Split introduces unrelated dependencies")
        if not set(parent.get("dependencies", [])) <= set(child.get("dependencies", [])):
            raise ValueError("Split must retain prerequisites")
        if child.get("verification_only", False) != parent.get("verification_only", False):
            raise ValueError("Split cannot change task role")
    child_ids = {t["id"] for t in children}
    for tid in set(old) - {task_id}:
        expected = dict(old[tid])
        deps = expected.get("dependencies", [])
        if task_id in deps:
            expected["dependencies"] = sorted((set(deps) - {task_id}) | child_ids)
        actual = dict(new[tid])
        if "dependencies" in actual:
            actual["dependencies"] = sorted(actual["dependencies"])
        if "dependencies" in expected:
            expected["dependencies"] = sorted(expected["dependencies"])
        if actual != expected:
            raise ValueError("Split changes unrelated task: " + tid)
    return children


def retain_intake(previous_directory, directory):
    """Carry immutable reference evidence into a separately reviewed revision."""
    previous_directory, directory = Path(previous_directory), Path(directory)
    if previous_directory.resolve() == directory.resolve():
        return
    state_path = previous_directory / "onboarding.json"
    evidence_path = previous_directory / "intake-evidence.json"
    if not state_path.is_file() or not evidence_path.is_file():
        raise ValueError("Original onboarding reference evidence is unavailable")
    state = agency.load_json(state_path)
    if not state.get("intake_evidence_sha256") or agency.sha_file(evidence_path) != state["intake_evidence_sha256"]:
        raise ValueError("Original onboarding reference evidence changed")
    directory.mkdir(parents=True, exist_ok=True)
    for name in ("intake-evidence.json", "onboarding.json"):
        source, destination = previous_directory / name, directory / name
        if destination.exists():
            if name == "intake-evidence.json" and agency.sha_file(destination) != state["intake_evidence_sha256"]:
                raise ValueError("Revision contains different intake evidence")
            if name == "onboarding.json" and agency.load_json(destination).get("intake_evidence_sha256") != state["intake_evidence_sha256"]:
                raise ValueError("Revision contains a different onboarding identity")
        else:
            with destination.open("xb") as stream:
                stream.write(source.read_bytes())


def migrate(profile, workspace, fingerprint, allow_assertion_revision=False, split_remaining=None, native_policy=None):
    profile = Path(profile).resolve(strict=True)
    workspace = Path(workspace).resolve(strict=True)
    compiled = workspace / "agency/compiled"
    plan = workspace / "agency/plan.json"
    approved_plan.verify(plan, fingerprint, compiled)
    cfg = agency.config_from(profile)
    root = Path(cfg["state_dir"])
    with agency.ownership(cfg, root):
        state = agency.read_state(root)
        if state.get("active") or state.get("engineering_claims") or state.get("reconciliation_required"):
            raise ValueError("Reconcile active work before migration")
        ledger_path = root / "requirements.json"
        ledger = agency.load_json(ledger_path) if ledger_path.exists() else {}
        incoming = {r["id"]: r for r in agency.load_json(compiled / "requirements.json")["requirements"]}
        previous_binding = cfg.get("approved_plan")
        previous_plan = None
        if previous_binding:
            approved_plan.verify(previous_binding["path"], previous_binding["sha256"], previous_binding["compiled"])
            previous_plan = agency.load_json(Path(previous_binding["path"]))
        incoming_plan = agency.load_json(plan)
        if split_remaining:
            if not previous_plan:
                raise ValueError("A split requires an existing approved plan")
            validate_remaining_split(previous_plan, incoming_plan, split_remaining)
            accepted = {d["task_id"] for d in state.get("decisions", []) if d.get("outcome") == "accepted"}
            if split_remaining in accepted:
                raise ValueError("Cannot split an accepted task")
        if previous_plan:
            originals = {rid for rid, item in previous_plan.get("adoption", {}).get("requirements", {}).items()
                         if item.get("kind") == "confirmed" and "client-acceptance-matrix" in item.get("refs", [])}
            definitions = {r["id"]: r for r in previous_plan["requirements"]}
            for rid in originals:
                if (rid not in incoming or incoming[rid]["text"] != definitions[rid]["text"]
                        or incoming_plan.get("guest_acceptance", {}).get(rid) != previous_plan.get("guest_acceptance", {}).get(rid)):
                    raise ValueError("Preserve authoritative acceptance definition and platform: " + rid)
        assertion_revision = bool(allow_assertion_revision and previous_plan
            and {k: v for k, v in previous_plan.items() if k != "checks"}
                == {k: v for k, v in incoming_plan.items() if k != "checks"}
            and previous_plan["checks"].keys() == incoming_plan["checks"].keys()
            and all(previous_plan["checks"][r]["test"] == incoming_plan["checks"][r]["test"]
                    for r in previous_plan["checks"]))
        for rid, status in ledger.get("lifecycle", {}).items():
            old = ledger["active"][rid]
            if old.get("origin") != "spec":
                continue
            if status in ("delivered", "regressed") and rid not in incoming:
                raise ValueError("Delivered requirements must remain in the plan: " + rid)
            if status in ("delivered", "regressed") and previous_plan:
                previous = next((r for r in previous_plan["requirements"] if r["id"] == rid), None)
                if (previous != incoming.get(rid) or
                        (not assertion_revision and previous_plan["checks"].get(rid) != incoming_plan["checks"].get(rid))):
                    raise ValueError("Preserve delivered requirements and their protected assertions; add a new ID: " + rid)
            if rid in incoming and old["version"] == incoming[rid]["version"] and any(
                    old.get(k) != v for k, v in incoming[rid].items() if k != "origin"):
                raise ValueError("Changed requirement needs a new version: " + rid)
        suite = compiled / "suite"
        manifest = workspace / "agency" / ("suite-manifest-" + fingerprint + ".json")
        inventory = {p.relative_to(suite).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
                     for p in suite.rglob("*") if p.is_file()}
        if manifest.exists():
            if agency.load_json(manifest) != inventory:
                raise ValueError("Existing suite manifest differs")
        else:
            agency.write_json(manifest, inventory)
        changes = {"tasks_file": str(compiled / "tasks.json"),
                   "requirements_file": str(compiled / "requirements.json"),
                   "approved_plan": {"path": str(plan), "sha256": fingerprint, "compiled": str(compiled)},
                   "protected_suite": {"root": str(suite), "manifest": str(manifest),
                       "sha256": agency.sha_file(manifest), "checks": agency.load_json(compiled / "checks.json")},
                   "objective": json.loads(plan.read_text(encoding="utf-8-sig"))["brief"]}
        original = agency.load_json(profile)
        revision = root / "plan-migrations" / uuid.uuid4().hex
        if previous_binding and previous_binding.get("delegation"):
            prior = agency.load_json(Path(previous_binding["delegation"]["path"]))
            if previous_plan.get("adoption", {}).get("version") == 3 and incoming_plan["brief"] != prior["authority"]:
                raise ValueError("Delegated objective changed; obtain new explicit milestone authority")
            current = agency.identity(agency.snapshot(cfg))
            if state.get("checkpoint") and current != state["checkpoint"]:
                raise ValueError("Source changed since the accepted checkpoint; reconcile before migration")
            delegation = revision / "delegation-approval.json"
            agency.write_json(delegation, dict(prior, plan_sha256=fingerprint,
                source_id=current["source_id"], review={"accepted": True, "method": "reviewed migration",
                            "previous_plan_sha256": previous_binding["sha256"]}))
            changes["approved_plan"]["delegation"] = {"path": str(delegation), "sha256": agency.sha_file(delegation)}
        if native_policy:
            # Bind only jobs already approved in this exact revised plan. Validate
            # the plan and resource together before publishing either profile change.
            from native_qa import binding as native_binding
            from native_qa.integration import policy as native_config, check_capability
            incoming = agency.load_json(Path(native_policy).resolve(strict=True))
            reviewed_cfg = dict(cfg, approved_plan=changes["approved_plan"])
            if (cfg.get("native_qa") or {}).get("checks") != incoming.get("checks"):
                # A reviewed revision may replace pending native jobs. Previously
                # delivered native obligations retain their exact approved proof contract.
                old_native = cfg.get("native_qa") or {}
                pending_platforms = set(incoming.get("guest_acceptance", {}).values())
                if (not pending_platforms or incoming.get("desktop_scope") != incoming_plan.get("desktop_scope")
                        or incoming.get("checks", []) != incoming_plan.get("native_checks", [])
                        or any(incoming_plan.get("guest_acceptance", {}).get(r) != p
                               for r, p in incoming.get("guest_acceptance", {}).items())):
                    raise ValueError("Native policy differs from the reviewed revised plan")
                for rid, status in ledger.get("lifecycle", {}).items():
                    if status != "delivered" or rid not in old_native.get("guest_acceptance", {}):
                        continue
                    platform = old_native["guest_acceptance"][rid]
                    if (incoming.get("guest_acceptance", {}).get(rid) != platform
                            or incoming.get("builds", {}).get(platform) != old_native.get("builds", {}).get(platform)
                            or [c for c in incoming.get("checks", []) if rid in c["requirements"]] !=
                               [c for c in old_native.get("checks", []) if rid in c["requirements"]]):
                        raise ValueError("Delivered native proof requires separate reviewed revalidation: " + rid)
                changes["native_qa"] = incoming
            else:
                bound = native_binding.candidate(agency, reviewed_cfg, dict(cfg, native_qa=incoming))
                changes["native_qa"] = bound["native_qa"]
            checked = native_config(dict(reviewed_cfg, native_qa=changes["native_qa"]))
            for platform in set(checked.get("guest_acceptance", {}).values()):
                check_capability(checked, {"platform": platform})
        updated = dict(cfg, **changes)
        project_runner.validate(updated)
        if previous_binding and previous_binding.get("path"):
            previous_directory = Path(previous_binding["path"]).parent
            # Explicitly compiled legacy plans may have no intake contract.
            # Bound adoption references must still be present and intact.
            if (previous_plan.get("adoption") or (previous_directory / "onboarding.json").exists()
                    or (previous_directory / "intake-evidence.json").exists()):
                retain_intake(previous_directory, plan.parent)
        agency.write_json(revision / "before.json", original)
        agency.write_json(revision / "after.json", dict(original, **changes))
        agency.write_json(profile, dict(original, **changes))
        agency.write_json(revision / "committed.json", {"plan_sha256": fingerprint, "at": agency.now()})
        import adoption
        adoption.record_prepared(workspace / "agency", profile)
    print("Migrated profile. Resume to revalidate the delivered regression floor.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--profile", required=True, type=Path)
    parser.add_argument("--workspace", required=True, type=Path)
    parser.add_argument("--approve", required=True, help="Reviewed plan SHA256")
    parser.add_argument("--allow-assertion-revision", action="store_true",
                        help="Approve assertion source changes with unchanged requirements, tasks and test identities")
    parser.add_argument("--split-remaining", metavar="TASK_ID",
                        help="Validate a reviewed structural split of an unfinished task")
    parser.add_argument("--native-policy", type=Path,
                        help="Bind the reviewed native provider policy with the approved plan revision")
    args = parser.parse_args()
    migrate(args.profile, args.workspace, args.approve, args.allow_assertion_revision, args.split_remaining,
            args.native_policy)
