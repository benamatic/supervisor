"""Readiness of operator-bound task prerequisites."""
import json
from pathlib import Path


def readiness(cfg, task_id):
    bindings = (cfg.get("task_prerequisites") or {}).get(task_id, [])
    if not bindings:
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
    return True
