"""Advance an explicitly approved owned recovery lease without controlling the guest.

The product must request its own hibernation and recovery shutdown. This
coordinator only observes those transitions and performs reviewed host boots.
"""
from . import contracts as c, qemu
from .recovery import launch_identity


def continue_operation(manager, lease_id, approval_sha256, candidate, plan_sha256, *, restore=False, secondary=False):
    """Advance until a product-controlled power transition needs observation.

    The caller retains the lease and retries only after observing progress.
    Unknown phases, changed bindings and uncertain power states fail closed.
    """
    c.candidate_identity(candidate)
    c.sha(plan_sha256)
    lease, operation = manager.recovery_owner(lease_id, approval_sha256, begin=True, budget=180, **({"restore": True} if restore else {}), **({"secondary": True} if secondary else {}))
    if operation.config["candidate"] != candidate or operation.contract["plan_sha256"] != plan_sha256:
        raise ValueError("Recovery candidate or approved plan differs")
    if lease["state"] == "ready" and not operation.journal.exists():
        current = manager.begin_recovery(lease_id, approval_sha256, **({"restore": True} if restore else {}), **({"secondary": True} if secondary else {}))
    else:
        current = operation.load()
        if lease["state"] == "ready" and current["phase"] != "finished":
            raise ValueError("Recovery ownership requires reconciliation")
    next_step = {
        "prepared": "observe_system_stopped",
        "system_stopped": "boot_recovery",
        "recovery_booting": "observe_recovery",
        "recovery_running": "observe_recovery_stopped",
        "recovery_stopped": "boot_system",
        "system_booting": "observe_system",
        "system_running": "finish",
    }
    for _ in range(len(next_step) + 1):
        phase = current["phase"]
        if phase == "finished":
            if manager.lease(lease_id)["state"] != "ready":
                current = manager.recovery_step(lease_id, approval_sha256, "finish", **({"restore": True} if restore else {}), **({"secondary": True} if secondary else {}))
            return {"status": "finished", "phase": phase, "product_verified": False}
        if phase not in next_step:
            raise ValueError("Recovery phase requires reconciliation")
        if phase in ("prepared", "recovery_running"):
            state = operation.state()
            if current["launch"] != launch_identity(state):
                raise ValueError("Recorded recovery launch identity changed")
            if not qemu.exited(state.get("pid")):
                return {"status": "waiting_for_guest_powerdown", "phase": phase,
                        "product_verified": False}
            qemu.confirm_stopped(state)
        current = manager.recovery_step(lease_id, approval_sha256, next_step[phase], **({"restore": True} if restore else {}), **({"secondary": True} if secondary else {}))
    raise ValueError("Recovery phase did not advance")
