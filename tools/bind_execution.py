"""Apply an explicitly reviewed execution-resource change to a stopped profile."""
import argparse
import copy
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "supervisor"))
import agency
import execution_readiness
import governance as gov
import project_runner
import routed
from inventory import sha

ALLOWED = {"project_qa", "execution_worker", "toolchain_root", "npm_dependencies", "locked_dependencies", "native_metadata"}


def bind_native_metadata(cfg, updated, specifications):
    """Add only metadata verified by the exact enrolled application receipt."""
    from native_qa import contracts as c
    from native_qa.enrollment import validate_app
    from native_qa.manager import Manager
    from native_qa.setup import select_registration
    native = cfg.get("native_qa") or {}
    if not isinstance(specifications, dict) or not specifications:
        raise ValueError("Supply an exact platform application descriptor")
    for platform, app in specifications.items():
        if platform not in ("windows", "linux") or platform not in native.get("builds", {}):
            raise ValueError("Unknown approved desktop build")
        deploy = native["builds"][platform]["deployment"]["config"]
        if deploy.get("node_app"):
            raise ValueError("Existing application descriptor requires a reviewed plan revision")
        app = validate_app(platform, app)
        root = Path(native["install_root"])
        registration = select_registration(root, platform)
        store = Manager(root / "smoke", {}, readonly=True)
        evidence = registration["smoke"]
        observed = store.evidence_config(evidence)
        if (not observed or c.digest(observed["vm"]) != c.digest(deploy["vm"])
                or any(observed.get(k) != deploy.get(k) for k in ("app", "template"))):
            raise ValueError("Application metadata does not match the enrolled deployment")
        actions = registration["actions"]
        if not store.verify(evidence, project=registration["project"], platform=platform,
                            candidate=observed["candidate"], config=observed,
                            test_id=c.digest(["setup-smoke", actions]), actions=actions):
            raise ValueError("Registered desktop observation is not current")
        detail = json.loads(Path(store.describe(evidence)["artifact"]).read_text(encoding="utf-8"))
        if detail.get("deployment", {}).get("app") != c.digest(app):
            raise ValueError("Application metadata does not match the observed deployment")
        updated["native_qa"]["builds"][platform]["deployment"]["config"]["node_app"] = app


def apply(profile, review):
    profile = Path(profile).resolve(strict=True)
    review = Path(review).resolve(strict=True)
    request = json.loads(review.read_text(encoding="utf-8-sig"))
    cfg = agency.config_from(profile)
    root = Path(cfg["state_dir"])
    with agency.ownership(cfg, root):
        cfg = agency.config_from(profile)
        state = agency.read_state(root)
        if state.get("active") or state.get("engineering_claims") or state.get("reconciliation_required") or (state.get("independent_qa") or {}).get("active"):
            raise ValueError("Reconcile active work before binding execution resources")
        checkpoint = agency.identity(agency.snapshot(cfg))
        resources = request.get("resources")
        if (not isinstance(resources, dict) or not resources or set(resources) - ALLOWED
                or request.get("profile_sha256") != sha(profile)
                or request.get("gate") != routed.gate_identity(cfg)
                or request.get("plan_sha256") != (cfg.get("approved_plan") or {}).get("sha256")
                or request.get("checkpoint") != checkpoint
                or state.get("checkpoint") != checkpoint
                or request.get("resources_sha256") != gov.digest(resources)
                or not str(request.get("reason", "")).strip()):
            raise ValueError("Review identity, checkpoint or resource scope differs")
        previous = agency.load_json(profile)
        updated = copy.deepcopy(previous)
        updated.update({key: value for key, value in resources.items() if key != "native_metadata"})
        if "native_metadata" in resources:
            bind_native_metadata(cfg, updated, resources["native_metadata"])
        temporary = profile.with_name("execution-review-" + gov.digest(request)[:16] + ".json")
        gov.atomic(temporary, updated)
        try:
            checked = agency.config_from(temporary)
            project_runner.system_tools(checked)
            error = execution_readiness.probe(checked)
            if error:
                raise ValueError(error)
            new_gate = routed.gate_identity(checked)
            record = {"review": request, "previous": previous, "new_gate": new_gate,
                      "new_profile_sha256": sha(temporary), "status": "prepared"}
            history = root / ("execution-binding-" + gov.digest(request) + ".json")
            if history.exists():
                raise ValueError("Execution binding already recorded")
            gov.atomic(history, record)
            temporary.replace(profile)
            gov.atomic(history, dict(record, status="bound"))
            directory = profile.parent.parent
            if (directory / "project-contract.json").is_file():
                import adoption
                adoption.record_prepared(directory, profile)
        finally:
            temporary.unlink(missing_ok=True)
    return history


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--profile", required=True, type=Path)
    parser.add_argument("--review", required=True, type=Path)
    args = parser.parse_args()
    print(apply(args.profile, args.review))
