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


def recovery_binding(contract, target_base_sha256=None):
    contract = c.recovery_contract(contract)
    if contract["version"] != 3:
        raise ValueError("Extended native lease requires reviewed capture")
    size = contract["target_logical_bytes"]
    result = {"contract_sha256": c.digest(contract), "target_logical_bytes": size}
    if contract.get("hibernate_broker"):
        result["hibernate_operations"] = [contract["operation_id"]]
        result["target_base_sha256"] = c.sha(target_base_sha256)
        if contract.get("secondary_operation_id"):
            result["hibernate_operations"].append(contract["secondary_operation_id"])
    return result


def validate_binding(binding):
    fields = {"contract_sha256", "target_logical_bytes"}
    if isinstance(binding, dict) and "hibernate_operations" in binding:
        fields.update(("hibernate_operations", "target_base_sha256"))
        c.sha(binding.get("target_base_sha256"))
        ops = binding["hibernate_operations"]
        if (not isinstance(ops, list) or not 1 <= len(ops) <= 2
                or len({c.identifier(op) for op in ops}) != len(ops)):
            raise ValueError("Invalid native hibernation operations")
    if not isinstance(binding, dict) or set(binding) != fields:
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
