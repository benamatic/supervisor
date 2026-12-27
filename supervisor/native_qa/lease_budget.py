"""Immutable, geometry-bound time budget for reviewed native recovery."""
from . import contracts as c

MAX_SECONDS = 12 * 3600


def recovery_seconds(size):
    # Capture/restore and independent verification can each read the complete
    # logical disk multiple times. Allow ten scans and a bounded boot allowance.
    if type(size) is not int or not 1024**2 <= size <= 64 * 1024**3 or size % 65536:
        raise ValueError("Unsupported native recovery geometry")
    scan = (size + 32 * 1024**2 - 1) // (32 * 1024**2) + 120
    seconds = 10 * scan + 1800
    if seconds > MAX_SECONDS:
        raise ValueError("Native recovery exceeds the bounded lease budget")
    return seconds


def recovery_binding(contract):
    contract = c.recovery_contract(contract)
    if contract["version"] != 3:
        raise ValueError("Extended native lease requires reviewed capture")
    size = contract["target_logical_bytes"]
    return {"contract_sha256": c.digest(contract), "target_logical_bytes": size}


def validate_binding(binding):
    if not isinstance(binding, dict) or set(binding) != {"contract_sha256", "target_logical_bytes"}:
        raise ValueError("Invalid native recovery lease binding")
    c.sha(binding["contract_sha256"])
    return recovery_seconds(binding["target_logical_bytes"])


def validate_deadline(binding, expires, now, *, enabled, platform, disposable):
    if not enabled or platform not in ("windows", "linux") or disposable is not True:
        raise ValueError("Reviewed native recovery leases are unavailable")
    seconds = validate_binding(binding)
    if not isinstance(expires, (int, float)) or not now < expires <= now + seconds:
        raise ValueError("Invalid reviewed native recovery deadline")
    return seconds
