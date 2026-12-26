"""Task-scoped operator prerequisite evidence and its read-only disposition."""
from dataclasses import asdict, dataclass
import json
from pathlib import Path


@dataclass(frozen=True)
class Blocker:
    capability: str
    owner: str
    reason: str
    action: str


@dataclass(frozen=True)
class Disposition:
    blockers: tuple = ()

    @property
    def ready(self):
        return not self.blockers

    def record(self):
        return {"status": "ready" if self.ready else "blocked",
                "blockers": [asdict(b) for b in self.blockers]}


def disposition(cfg, task_id, required_capabilities=(), *, requires_binding=True):
    bindings = (cfg.get("task_prerequisites") or {}).get(task_id, [])
    required = set(required_capabilities)
    resources = {b.get("id") for b in bindings if b.get("kind") == "resource"}
    blockers = []

    def blocked(capability, reason):
        blockers.append(Blocker(capability, "operator", reason,
                                "Review and bind a current prerequisite receipt for this task"))

    for capability in sorted(required - resources):
        blocked(capability, "No reviewed resource binding")
    if requires_binding and not bindings and not required:
        blocked(task_id, "No prerequisite binding")
    for binding in bindings:
        if (binding.get("kind") not in ("engineering", "resource", "acceptance")
                or not binding.get("id") or not binding.get("identity")):
            raise ValueError("Invalid operator prerequisite binding")
        capability = binding["id"]
        try:
            receipt = json.loads(Path(binding["receipt"]).read_text(encoding="utf-8-sig"))
        except (OSError, ValueError, KeyError):
            blocked(capability, "Prerequisite receipt unavailable or invalid")
            continue
        if any(receipt.get(k) != binding[k] for k in ("id", "kind", "identity")) or receipt.get("state") != "ready":
            blocked(capability, "Prerequisite identity or ready state does not match")
            continue
        if capability in required:
            from inventory import sha
            import project_runner
            try:
                evidence = Path(receipt["evidence_path"]).resolve(strict=True)
                root = Path(cfg["state_dir"]).resolve()
                if (not evidence.is_relative_to(root) or sha(evidence) != receipt["evidence_sha256"]
                        or receipt["configuration_sha256"] != project_runner.check_configuration(cfg)):
                    blocked(capability, "Prerequisite evidence is stale or outside the owned state")
            except (OSError, KeyError, ValueError):
                blocked(capability, "Prerequisite evidence unavailable or invalid")
    return Disposition(tuple(blockers))


def readiness(cfg, task_id, required_capabilities=()):
    """Compatibility entry point for existing task contracts."""
    return disposition(cfg, task_id, required_capabilities).ready
