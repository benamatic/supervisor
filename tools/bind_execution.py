"""Apply an explicitly reviewed execution-resource change to a stopped profile."""
import argparse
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

ALLOWED = {"project_qa", "execution_worker", "toolchain_root", "npm_dependencies", "locked_dependencies"}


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
        updated = dict(previous, **resources)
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
        finally:
            temporary.unlink(missing_ok=True)
    return history


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--profile", required=True, type=Path)
    parser.add_argument("--review", required=True, type=Path)
    args = parser.parse_args()
    print(apply(args.profile, args.review))
