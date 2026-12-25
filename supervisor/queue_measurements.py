"""Observed scheduler blocker intervals. Missing history remains unknown."""


def observe(state, blockers, at):
    changed = "queue_waits" not in state
    ledger = state.setdefault("queue_waits", {"open": {}, "closed": [], "dropped": 0})
    current = {}
    for blocker in blockers:
        identity = blocker.get("id")
        if not isinstance(identity, str):
            continue
        cause = blocker.get("kind")
        cause = cause if cause in ("resource", "operator", "dependency", "infrastructure", "model") else "unclassified"
        current[(identity, cause)] = {"task": identity, "cause": cause}
    opened = ledger["open"]
    for key, row in list(opened.items()):
        if (row["task"], row["cause"]) not in current:
            ledger["closed"].append(dict(row, ended=at))
            del opened[key]
            changed = True
    for (task, cause), row in current.items():
        key = task + ":" + cause
        if key not in opened:
            opened[key] = dict(row, started=at)
            changed = True
    if len(ledger["closed"]) > 1000:
        excess = len(ledger["closed"]) - 1000
        del ledger["closed"][:excess]
        ledger["dropped"] += excess
    return changed
