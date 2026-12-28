"""Apply an explicitly reviewed execution-resource change to a stopped profile."""
import argparse
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "supervisor"))
import agency
import execution_readiness
import governance as gov
import project_runner


def bind_native_resources(cfg, updated, selection):
    """Select a verified deployment registration without changing approved jobs."""
    from native_qa import contracts as c
    from native_qa.integration import desktop_recipe_ready
    from native_qa.manager import Manager
    from native_qa.setup import select_registration
    if not isinstance(selection, dict) or set(selection) != {"platform", "install_root", "template_sha256"}:
        raise ValueError("Supply an exact reviewed desktop registration")
    platform = selection["platform"]
    native = updated.get("native_qa") or {}
    if platform not in ("windows", "linux") or platform not in native.get("builds", {}):
        raise ValueError("Desktop resource is outside the approved build scope")
    root = Path(selection["install_root"]).resolve(strict=True)
    registration = select_registration(root, platform)
    if registration.get("template") != selection["template_sha256"]:
        raise ValueError("Registered template differs from the reviewed identity")
    store = Manager(root / "smoke", {}, readonly=True)
    observed = store.evidence_config(registration["smoke"])
    deploy = native["builds"][platform]["deployment"]["config"]
    if (not observed or any(observed.get(k) != deploy.get(k) for k in ("app", "template"))
            or not store.verify(registration["smoke"], project=registration["project"], platform=platform,
                candidate=observed["candidate"], config=observed,
                test_id=c.digest(["setup-smoke", registration["actions"]]), actions=registration["actions"])):
        raise ValueError("Replacement registration does not prove the approved deployment")
    native["install_root"] = str(root)
    deploy["vm"] = observed["vm"]
    for name in native["builds"]:
        if name in ("windows", "linux"):
            desktop_recipe_ready(native, name)


def bind_native_policy(cfg, updated, incoming):
    """Bind resources for existing provider obligations through the shared binder."""
    from native_qa import binding
    plan = agency.load_json(Path(cfg["approved_plan"]["path"]))
    existing = (cfg.get("native_qa") or {}).get("builds", {})
    approved = set(plan.get("guest_acceptance", {}).values())
    if (not isinstance(incoming, dict) or not isinstance(incoming.get("builds"), dict)
            or set(incoming["builds"]) - approved - set(existing)
            or incoming.get("desktop_scope") != plan.get("desktop_scope")):
        raise ValueError("Native policy differs from the approved provider scope")
    bound = binding.candidate(agency, cfg, dict(updated, native_qa=incoming))
    bound.update({key: value for key, value in updated.items() if key != "native_qa"})
    return bound


def bind_codex_read_roots(cfg, previous, updated, additions):
    """Append verified toolchains or their exact pinned Markdown/JSON brief files."""
    if cfg.get("mode") != "project" or not isinstance(additions, list) or not additions:
        raise ValueError("Supply a nonempty list of approved toolchain roots")
    tools = {Path(item["root"]).resolve(strict=True): item
             for item in (cfg.get("execution_worker") or {}).get("toolchains", [])}
    existing = list(previous.get("codex_read_roots", []))
    seen = {Path(p).resolve() for p in cfg.get("codex_read_roots", [])}
    approved = []
    verified_roots = set()
    for value in additions:
        if not isinstance(value, str) or not Path(value).is_absolute():
            raise ValueError("Codex read additions must be absolute toolchain roots")
        path = Path(value)
        resolved = path.resolve(strict=True)
        root = next((root for root in tools if resolved == root or root in resolved.parents), None)
        if path != resolved or root is None or resolved in seen:
            raise ValueError("Codex read addition is linked, duplicate or outside the pinned toolchains")
        item = tools[root]
        if root not in verified_roots:
            verified = project_runner.verify_inventory(root, item["manifest"], item["manifest_sha256"])
            if verified != root:
                raise ValueError("Codex read toolchain identity differs")
            verified_roots.add(root)
        if resolved != root:
            from inventory import read
            if not resolved.is_file() or resolved.suffix.lower() not in (".md", ".json"):
                raise ValueError("Codex read addition must be a pinned Markdown or JSON brief")
            if resolved.relative_to(root).as_posix() not in read(Path(item["manifest"])):
                raise ValueError("Codex read brief is absent from the pinned inventory")
        seen.add(resolved)
        approved.append(str(resolved))
    updated["codex_read_roots"] = existing + approved



def apply_v2(profile, review):
    from supervisor import sprint_state
    from supervisor.project_contract import required_criteria, read_json
    from supervisor.sprint_runtime import config, file_ref, profile_inputs, snapshot_for
    previous = read_json(profile)
    contract, approval = profile_inputs(previous)
    cfg = config(previous)
    root = Path(cfg["state_dir"])
    request = read_json(review)
    resources = request.get("resources")
    permitted = {"execution_worker", "toolchain_root", "project_qa", "resource_bindings", "native_qa"}

    def check_resources(resources, permitted, request, file_ref, state):
        if (
            not isinstance(resources, dict)
            or not resources
            or set(resources) - permitted
            or request.get("profile_sha256") != file_ref(profile)["sha256"]
            or request.get("contract_sha256") != state["contract_sha256"]
            or request.get("checkpoint") != state["checkpoint"]
            or request.get("resources_sha256") != gov.digest(resources)
            or not str(request.get("reason", "")).strip()
        ):
            raise ValueError("Reviewed profile, contract, checkpoint or resource scope differs")

    with agency.ownership(cfg, root):
        state = sprint_state.load(root / "state.json")
        if state["active"] or state["reconciliation_required"] or agency.pending_worker_records(root):
            raise ValueError("Reconcile active work before binding execution resources")
        if state["approval_ref"] != previous["approval"] or not agency.same_tree(
                agency.snapshot(cfg), snapshot_for(state["checkpoint"])):
            raise ValueError("Approved source checkpoint changed")
        history = root / ("execution-binding-" + gov.digest(request) + ".json")
        if history.is_file():
            record = read_json(history)
            if record.get("new_profile_sha256") == file_ref(profile)["sha256"]:
                gov.atomic(history, dict(record, status="bound"))
                return history
            if record.get("status") != "prepared" or record.get("prior_profile_sha256") != file_ref(profile)["sha256"]:
                raise ValueError("Prior binding needs reconciliation")
        check_resources(resources, permitted, request, file_ref, state)
        proposed = dict(previous, **resources)
        if "native_qa" in resources:
            before = previous.get("native_qa", {})
            native = proposed["native_qa"]
            if before and any(native.get(key, []) != before.get(key, []) for key in ("checks", "guest_acceptance", "required_platforms")):
                raise ValueError("Native resource binding cannot change approved observations")
            definitions = {row["id"]: row["target"] for row in required_criteria(contract)}
            for check in native.get("checks", []):
                if not check.get("requirements") or any(
                    rid not in definitions or definitions[rid]["platform"] not in ("any", check["platform"])
                    for rid in check["requirements"]):
                    raise ValueError("Native check is outside the approved criterion scope")
            native["contract_sha256"] = state["contract_sha256"]
        profile_inputs(proposed)
        checked = config(proposed)
        project_runner.validate(checked)
        if checked.get("execution_worker"):
            readiness = execution_readiness.observe(checked, force=True)
            if readiness.reason:
                raise ValueError(readiness.reason)
        if "native_qa" in resources:
            from native_qa.integration import policy, check_capability
            native = policy(checked)
            for platform in {check["platform"] for check in native.get("checks", [])}:
                check_capability(native, {"platform": platform})
        new_hash = __import__("hashlib").sha256(gov.canonical(proposed) + b"\n").hexdigest()
        record = {"review": request, "prior_profile_sha256": file_ref(profile)["sha256"],
                  "new_profile_sha256": new_hash, "status": "prepared", "at": gov.utc()}
        gov.atomic(history, record)
        gov.atomic(profile, proposed)
        gov.atomic(history, dict(record, status="bound"))
        return history


def apply(profile, review):
    profile = Path(profile).resolve(strict=True)
    review = Path(review).resolve(strict=True)
    if agency.load_json(profile).get("profile_version") == 2:
        return apply_v2(profile, review)
    raise ValueError("Legacy resource binding requires its compatible pinned Supervisor v0.3.x release")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--profile", required=True, type=Path)
    parser.add_argument("--review", required=True, type=Path)
    args = parser.parse_args()
    print(apply(args.profile, args.review))
