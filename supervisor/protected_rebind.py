"""Resolve a retained protected check through reviewed assertion-only migrations."""
from pathlib import Path

import approved_plan
import project_runner


def equivalent(a, cfg, root, expected, command):
    """Accept only the same named check across a verified migration chain."""
    if expected.get("group") != "protected_commands" or not expected.get("tests"):
        return False
    try:
        approved_plan.verify_profile(cfg)
        current = cfg
        seen = set()
        for _ in range(32):
            fingerprint = current["approved_plan"]["sha256"]
            if fingerprint in seen:
                return False
            seen.add(fingerprint)
            current_pairs = project_runner.protected_commands(current)
            if not any(argv == command and set(expected["tests"]) <= set(rule.get("expected_tests") or [])
                       for argv, rule in current_pairs):
                return False
            previous = None
            for record in (Path(root) / "plan-migrations").glob("*/committed.json"):
                commit = a.load_json(record)
                if commit.get("plan_sha256") != fingerprint:
                    continue
                after = a.load_json(record.parent / "after.json")
                before = a.load_json(record.parent / "before.json")
                if after.get("approved_plan") != current.get("approved_plan"):
                    continue
                previous = before
                break
            if previous is None:
                return False
            approved_plan.verify_profile(previous)
            old_plan = a.load_json(Path(previous["approved_plan"]["path"]))
            new_plan = a.load_json(Path(current["approved_plan"]["path"]))
            if ({k: v for k, v in old_plan.items() if k != "checks"} !=
                    {k: v for k, v in new_plan.items() if k != "checks"}
                    or old_plan["checks"].keys() != new_plan["checks"].keys()
                    or any({k: v for k, v in old_plan["checks"][rid].items() if k != "python"} !=
                           {k: v for k, v in new_plan["checks"][rid].items() if k != "python"}
                           for rid in old_plan["checks"])):
                return False
            old_suite = previous["protected_suite"]["root"]
            new_suite = current["protected_suite"]["root"]
            for old_argv, old_rule in project_runner.protected_commands(previous):
                if old_argv != expected["command"] or not set(expected["tests"]) <= set(old_rule.get("expected_tests") or []):
                    continue
                rebound = [arg.replace(old_suite, new_suite) for arg in old_argv]
                if rebound == command and any(argv == rebound and rule == old_rule for argv, rule in current_pairs):
                    return True
            # Walk backwards while keeping the target command bound to each suite.
            command = [arg.replace(new_suite, old_suite) for arg in command]
            current = previous
    except (OSError, ValueError, KeyError, TypeError):
        return False
    return False
