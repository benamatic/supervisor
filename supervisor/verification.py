"""Optional approved descriptions of what each check actually observes."""

LIGHT = {"static", "component", "simulation", "integration"}
NATIVE = {"user", "platform", "device"}


def validate(value, native=False):
    if not isinstance(value, dict) or set(value) != {
            "version", "fidelity", "purpose", "assertion", "fixture", "dependencies", "testability"}:
        raise ValueError("Invalid verification description")
    if (type(value["version"]) is not int or value["version"] != 1
            or value["fidelity"] not in (NATIVE if native else LIGHT)
            or value["purpose"] not in ({"affected", "acceptance"} if native else {"routine"})
            or any(not isinstance(value[k], str) or not value[k].strip()
                   for k in ("assertion", "fixture", "testability"))
            or not isinstance(value["dependencies"], list)
            or any(not isinstance(d, str) or not d.strip() for d in value["dependencies"])):
        raise ValueError("Invalid verification fidelity or purpose")


def native_selection(check, impact, protected, final=False, only=None):
    """Defer clearly unaffected journeys until final acceptance."""
    strategy = check.get("verification")
    if final or only is not None or not impact or impact.get("fallback"):
        return "run", "final or conservative native verification"
    from native_qa.contracts import path_matches
    changed = impact.get("changed_paths")
    if changed is None or "impacted" not in impact:
        return "run", "unknown changed paths"
    scopes = check["paths"] + (check.get("fixture_state") or {}).get("paths", [])
    if any(path_matches(path, scope) for path in changed for scope in scopes):
        return "run", "native workflow inputs changed"
    if not set(check["requirements"]) & set(impact.get("impacted", [])):
        return "defer", "unaffected native journey required at final acceptance"
    if not strategy or strategy["purpose"] == "affected":
        return "run", "affected native behavior"
    lightweight = {rid for rule in protected
                   if (rule.get("verification") or {}).get("fidelity") in
                   {"component", "simulation", "integration"}
                   for rid in rule.get("requirement_ids", [])}
    if not set(check["requirements"]) <= lightweight:
        return "run", "no approved executable counterpart"
    if strategy["fidelity"] != "user":
        return "run", "affected platform or device behavior"
    return "defer", "native acceptance required at final review or when workflow inputs change"
