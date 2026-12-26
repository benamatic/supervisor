"""Locate accepted evidence after an exact reviewed native-only binding."""
from pathlib import Path

import governance as gov


def accepted_origin(a, cfg, root, state, candidate, task):
    import routed
    profile = Path(cfg["_config_path"])
    current_gate = routed.gate_identity(cfg)
    for path in sorted(Path(root).glob("execution-binding-*.json"), reverse=True):
        record = a.load_json(path)
        review = record.get("review") or {}
        resources = review.get("resources") or {}
        if (record.get("status") != "bound" or set(resources) != {"native_resources"}
                or path.stem != "execution-binding-" + gov.digest(review)
                or review.get("resources_sha256") != gov.digest(resources)
                or record.get("new_profile_sha256") != a.sha_file(profile)
                or record.get("new_gate") != current_gate or review.get("checkpoint") != candidate):
            continue
        previous = record.get("previous") or {}
        current = a.load_json(profile)
        if ({k: v for k, v in previous.items() if k != "native_qa"} !=
                {k: v for k, v in current.items() if k != "native_qa"}):
            continue
        for decision in reversed(state.get("decisions", [])):
            if (decision.get("outcome") == "accepted" and decision.get("task_id") == task["id"]
                    and decision.get("task_signature") == a.task_signature(task)
                    and decision.get("checkpoint") == candidate):
                cycle = Path(decision["proof_path"]).resolve()
                checkpoint = cycle / "qa-checkpoint.json"
                reference = (decision.get("validation") or {}).get("qa_checkpoint") or {}
                if (reference.get("path") != str(checkpoint) or not checkpoint.is_file()
                        or reference.get("sha256") != a.sha_file(checkpoint)):
                    continue
                saved = a.load_json(checkpoint)
                if (cycle.parent == (Path(root) / "runs").resolve()
                        and saved.get("gate") == review.get("gate")
                        and saved.get("local_gate") == routed.gate_identity(cfg, include_native=False)
                        and saved.get("candidate") == candidate
                        and saved.get("task") == a.task_signature(task)):
                    return cycle, decision, path
    return None
