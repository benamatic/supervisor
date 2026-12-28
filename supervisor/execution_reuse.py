"""Locate accepted evidence after an exact reviewed native-only binding."""
from pathlib import Path

import governance as gov


def accepted_origin(a, cfg, root, state, candidate, task):
    import routed
    profile = Path(cfg["_config_path"])
    current_gate = routed.gate_identity(cfg)
    current = a.load_json(profile)
    task_signature = a.task_signature(task)
    local_gate = routed.gate_identity(cfg, include_native=False)
    profile_hash = a.sha_file(profile)
    decisions = [d for d in reversed(state.get("decisions", []))
                 if all(d.get(k) == v for k, v in (("outcome", "accepted"), ("task_id", task["id"]),
                        ("task_signature", task_signature), ("checkpoint", candidate)))]

    def origin_changed(record, expected, resources, path, review):
        return (
            any(record.get(k) != v for k, v in expected.items())
            or set(resources) != {"native_resources"}
            or path.stem != "execution-binding-" + gov.digest(review)
            or review.get("resources_sha256") != gov.digest(resources)
            or review.get("checkpoint") != candidate
        )

    for path in sorted(Path(root).glob("execution-binding-*.json"), reverse=True):
        record = a.load_json(path)
        review = record.get("review") or {}
        resources = review.get("resources") or {}
        expected = {"status": "bound", "new_profile_sha256": profile_hash, "new_gate": current_gate}
        if (origin_changed(record, expected, resources, path, review)):
            continue
        previous = record.get("previous") or {}
        without_native = lambda profile: {k: v for k, v in profile.items() if k != "native_qa"}
        if without_native(previous) != without_native(current):
            continue
        for decision in decisions:
            cycle = Path(decision["proof_path"]).resolve()
            checkpoint = cycle / "qa-checkpoint.json"
            reference = (decision.get("validation") or {}).get("qa_checkpoint") or {}
            if (reference.get("path") != str(checkpoint) or not checkpoint.is_file()
                    or reference.get("sha256") != a.sha_file(checkpoint)):
                continue
            saved = a.load_json(checkpoint)
            expected = {"gate": review.get("gate"), "local_gate": local_gate, "candidate": candidate, "task": task_signature}
            if cycle.parent == (Path(root) / "runs").resolve() and all(saved.get(k) == v for k, v in expected.items()):
                return cycle, decision, path
    return None
