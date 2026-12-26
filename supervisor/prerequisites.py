"""Readiness of operator-bound task prerequisites."""
import json
from pathlib import Path


def readiness(cfg, task_id, required_capabilities=()):
    bindings = (cfg.get("task_prerequisites") or {}).get(task_id, [])
    if not bindings:
        return False
    required = set(required_capabilities)
    if not required <= {row.get("id") for row in bindings if row.get("kind") == "resource"}:
        return False
    for binding in bindings:
        if (binding.get("kind") not in ("engineering", "resource", "acceptance")
                or not binding.get("id") or not binding.get("identity")):
            raise ValueError("Invalid operator prerequisite binding")
        try:
            receipt = json.loads(Path(binding["receipt"]).read_text(encoding="utf-8-sig"))
        except (OSError, ValueError, KeyError):
            return False
        if any(receipt.get(k) != binding[k] for k in ("id", "kind", "identity")) or receipt.get("state") != "ready":
            return False
        if binding["id"] in required:
            from inventory import sha
            import project_runner
            try:
                evidence = Path(receipt["evidence_path"]).resolve(strict=True)
                root = Path(cfg["state_dir"]).resolve()
                if (not evidence.is_relative_to(root) or sha(evidence) != receipt["evidence_sha256"]
                        or receipt["configuration_sha256"] != project_runner.check_configuration(cfg)):
                    return False
            except (OSError, KeyError, ValueError):
                return False
    return True
