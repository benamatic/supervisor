"""Deploy the verified checkpoint to an explicitly selected disposable folder."""
import argparse
import json
import os
from pathlib import Path
import sys
import time
import uuid

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "supervisor"))
import agency as a
import demo_deployment
import governance as gov
import isolated_worker
import project_runner
import routed


def _check_state(state, root, identity):
    if (
        state.get("active")
        or state.get("engineering_claims")
        or state.get("reconciliation_required")
        or a.pending_worker_records(root)
        or state.get("checkpoint") != identity
        or not any(d["checkpoint"] == identity for d in state["decisions"])
    ):
        raise ValueError("Deployment requires a quiescent, accepted checkpoint")
    if a.control(root) != "run":
        raise ValueError("Supervisor control is paused or stopped")


def run(config, destination):
    cfg = a.config_from(config)
    if cfg["mode"] != "project":
        raise ValueError("Demo deployment requires a project profile")
    root = Path(cfg["state_dir"])
    destination = destination.resolve()
    protected = [Path(cfg[key]).resolve() for key in ("source_root", "state_dir", "tasks_file")]
    protected.extend(Path(cfg["execution_worker"][key]).resolve() for key in ("root", "manifest"))
    protected.extend(Path(cfg["protected_suite"][key]).resolve() for key in ("root", "manifest"))
    protected.append(Path(cfg["_config_path"]))
    for item in (cfg.get("project_qa") or {}).get("read_roots", []):
        protected.extend(Path(item[key]).resolve() for key in ("path", "manifest"))
    if cfg.get("requirements_file"):
        protected.append(Path(cfg["requirements_file"]).resolve())
    if any(destination.is_relative_to(path) or path.is_relative_to(destination) for path in protected):
        raise ValueError("Deployment destination must be separate from project and trusted inputs")
    with a.ownership(cfg, root):
        state = a.read_state(root)
        base = a.snapshot(cfg)
        identity = a.identity(base)
        _check_state(state, root, identity)
        ledger, _ = routed.requirements(cfg, root, current=identity)
        delivered = [rid for rid, status in ledger["lifecycle"].items() if status == "delivered"]
        if not delivered or any(status in ("regressed", "open") for status in ledger["lifecycle"].values()):
            raise ValueError("Deployment requires current requirement verification")
        state["cycle"] += 1
        cycle = root / "runs" / f"cycle-{state['cycle']:06d}-{uuid.uuid4().hex[:8]}"
        cycle.mkdir(parents=True)
        (cycle / "evidence").mkdir()
        active = {"cycle_id": cycle.name, "directory": str(cycle), "stage": str(cycle / "stage"),
                  "phase": "deployment_verification", "base": identity, "leases": [],
                  "pid": os.getpid(), "started_at": a.now(), "started_epoch": time.time(),
                  "run_id": uuid.uuid4().hex, "policy": a.current_policy(cfg, root)}
        state.update(active=active, status="running")
        gov.atomic(root / "state.json", state)
        gate = routed.gate_identity(cfg)

        def stop():
            return a.control(root) != "run"

        def verify(payload):
            stage = cycle / "stage"
            a.make_stage(dict(cfg, source_root=str(payload)), base, stage, cycle, stop)
            stage_cfg = a.stage_config(cfg, stage, base)
            task = {"id": "DEPLOY-DEMO"}
            checks = {}
            for group in ("validation_commands", "test_commands", "protected_commands"):
                commands = rules = None
                if group == "protected_commands":
                    pairs = project_runner.protected_commands(cfg, delivered)
                    commands, rules = [pair[0] for pair in pairs], [pair[1] for pair in pairs]
                rows, _ = a.run_checks(cfg, state, root, cycle, stage_cfg, base, base, task, stop,
                                       group, isolated=True, commands=commands, count_rules=rules,
                                       protected_ids=delivered)
                if any(row["exit_code"] or row.get("worker_error") for row in rows):
                    raise ValueError("Deployment check failed: " + group)
                if group != "validation_commands" and not rows:
                    raise ValueError("Deployment verification lacks " + group)
                summary = cycle / "evidence" / (group + ".json")
                checks[group] = {"path": str(summary), "sha256": a.sha_file(summary)}
            if (stop() or isolated_worker.pending(cycle) or a.identity(a.snapshot(cfg)) != identity or
                    routed.gate_identity(a.config_from(config)) != gate):
                raise ValueError("Deployment verification identity or ownership changed")
            return {"cycle": cycle.name, "checks": checks, "gate_sha256": gate}

        try:
            result = demo_deployment.deploy(destination, Path(cfg["source_root"]), identity, base["files"], verify)
            gov.atomic(cycle / "deployment-result.json", result)
            state["deployment"] = {"root": str(destination), **result}
            return result
        finally:
            if isolated_worker.pending(cycle):
                state.update(reconciliation_required=True, status="interrupted")
            else:
                state.update(active=None, status="idle")
            gov.atomic(root / "state.json", state)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, required=True)
    parser.add_argument("--destination", type=Path, required=True)
    parser.add_argument("--acknowledge", action="store_true", required=True)
    args = parser.parse_args()
    print(json.dumps(run(args.config, args.destination), indent=2))


if __name__ == "__main__":
    main()
