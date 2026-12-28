"""Apply additive, already-approved provider bindings at a quiescent boundary."""
import copy
from pathlib import Path

import governance as gov
from qa_coverage import provider_block
from project_commands import working_directories


PENDING = "pending-native-binding.json"


def _additional_checks(previous, checks, plan, incoming):
    previous_checks = (previous.get("native_qa") or {}).get("checks", [])
    if previous_checks and checks and checks != previous_checks:
        raise ValueError("Existing native checks require a reviewed plan revision")
    approved = {
        rid: platform
        for rid, platform in plan.get("guest_acceptance", {}).items()
        if provider_block(plan, rid)
    }
    additions = {
        rid: platform for rid, platform in approved.items() if platform in incoming.get("builds", {})
    }
    if not additions:
        raise ValueError("Recipe does not resolve an approved desktop prerequisite")
    return additions


def candidate(a, cfg, data):
    profile = Path(cfg["_config_path"])
    previous = a.load_json(profile)
    if any(data.get(group, []) != cfg.get(group, []) for group in ("test_commands", "validation_commands")):
        raise ValueError("Existing project commands changed; review the plan revision")
    if working_directories(data) != working_directories(cfg):
        raise ValueError("Existing project command working directories changed")
    incoming = copy.deepcopy(data.get("native_qa"))
    plan = a.load_json(Path(cfg["approved_plan"]["path"]))
    if not incoming:
        raise ValueError("Supply the approved pending provider recipe")
    checks = incoming.get("checks", [])
    if checks and checks != plan.get("native_checks", []):
        raise ValueError("Native checks differ from the approved plan")
    additions = _additional_checks(previous, checks, plan, incoming)
    if any(plan.get("guest_acceptance", {}).get(rid) != platform for rid, platform in incoming.get("guest_acceptance", {}).items()):
        raise ValueError("Provider binding changed an approved acceptance platform")
    native = copy.deepcopy(previous.get("native_qa") or {})
    existing = cfg.get("native_qa") or {}
    if native:
        for key in ("project", "install_root", "max_active", "max_memory_mb"):
            if key in incoming and incoming[key] != existing.get(key, incoming[key]):
                raise ValueError("Existing native configuration changed: " + key)
        for key in ("builds", "nodes"):
            for platform, recipe in incoming.get(key, {}).items():
                if platform in existing.get(key, {}) and recipe != existing[key][platform]:
                    raise ValueError("Existing native resource changed: " + platform)
                if platform not in native.get(key, {}):
                    native.setdefault(key, {})[platform] = recipe
    else:
        native = incoming
    native.setdefault("checks", [])
    if checks:
        native["checks"] = checks
    native.setdefault("guest_acceptance", {}).update(additions)
    return dict(previous, native_qa=native)


def apply(a, cfg, root, state, data):
    import project_runner
    from .integration import policy, capabilities, check_capability
    if (state.get("active") or state.get("engineering_claims") or state.get("reconciliation_required")
            or (state.get("independent_qa") or {}).get("active")):
        raise ValueError("Reconcile active work before binding native resources")
    profile = Path(cfg["_config_path"])
    previous = a.load_json(profile)
    updated = candidate(a, cfg, data)
    if updated == previous:
        return cfg
    temporary = profile.with_name("native-provisioning-" + gov.digest(updated)[:16] + ".json")
    gov.atomic(temporary, updated)
    checked = a.config_from(temporary)
    project_runner.validate(checked)
    native = policy(checked)
    for platform in set(native["guest_acceptance"].values()) & capabilities(native).keys():
        check_capability(native, {"platform": platform})
    gov.atomic(root / ("native-binding-before-" + gov.digest(previous)[:16] + ".json"), previous)
    gov.atomic(profile, updated)
    return a.config_from(profile)
