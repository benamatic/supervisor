"""Optional desktop target constraints carried from intake to native execution."""

DESKTOP = frozenset(("windows", "linux"))


class PlatformScopeConflict(ValueError):
    """An authoritative acceptance requires a different platform."""


def validate(scope):
    if not isinstance(scope, dict) or set(scope) != {"target", "allowed"}:
        raise ValueError("Invalid desktop platform scope")
    allowed = scope["allowed"]
    if (not isinstance(allowed, list) or not allowed or len(set(allowed)) != len(allowed)
            or not set(allowed) <= DESKTOP or scope["target"] not in allowed):
        raise ValueError("Target must be an allowed Windows or Linux platform")
    return scope["target"]


def check_platforms(scope, platforms):
    target = validate(scope)
    conflicts = set(platforms) - {target}
    if conflicts:
        raise PlatformScopeConflict("Platform scope conflict: target " + target + "; requested "
                         + ", ".join(sorted(conflicts)) + ". Retain the acceptance for operator review.")


def check_plan(plan):
    scope = plan.get("desktop_scope")
    if scope is None:
        return
    platforms = set(plan.get("native_builds", {})) | set(plan.get("native_apps", {}))
    platforms.update(plan.get("guest_acceptance", {}).values())
    platforms.update(c["platform"] for c in plan.get("native_checks", []))
    for row in plan["requirements"]:
        platforms.update(row.get("native_platforms", []))
    for values in plan.get("live_requirements", {}).values():
        platforms.update(values)
    check_platforms(scope, platforms)
