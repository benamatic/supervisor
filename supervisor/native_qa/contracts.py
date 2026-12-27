"""Restricted native QA data contracts. Requests never contain commands."""
import hashlib
import json
import re
import fnmatch

PLATFORMS = ("windows", "linux", "web", "android", "ios")
OPERATIONS = {
    "windows": {"launch", "windows", "elements", "click", "type", "scroll", "state", "screenshot", "logs", "assert"},
    "linux": {"launch", "windows", "elements", "click", "type", "scroll", "state", "screenshot", "logs", "assert"},
    "web": {"navigate", "click", "type", "state", "screenshot", "logs", "assert", "http", "health", "restart"},
    "android": {"launch", "elements", "click", "type", "scroll", "state", "screenshot", "logs", "assert"},
    "ios": {"launch", "elements", "click", "type", "scroll", "state", "screenshot", "logs", "assert"},
}
IDENTIFIER = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,99}\Z")
SHA = re.compile(r"[0-9a-f]{64}\Z")


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":"),
                                     ensure_ascii=False).encode()).hexdigest()


def path_matches(path, pattern):
    return (pattern.endswith("/") and path.startswith(pattern)) or fnmatch.fnmatchcase(path, pattern)


def identifier(value):
    if not isinstance(value, str) or not IDENTIFIER.fullmatch(value):
        raise ValueError("Invalid native QA identifier")
    return value


def sha(value):
    if not isinstance(value, str) or not SHA.fullmatch(value):
        raise ValueError("Expected SHA-256 identity")
    return value


def candidate_identity(value):
    if not isinstance(value, dict) or set(value) != {"source_id", "tree_id", "candidate_id"}:
        raise ValueError("Exact candidate identity required")
    sha(value["source_id"])
    sha(value["tree_id"])
    identifier(value["candidate_id"])
    return value


def recovery_contract(value):
    """Operator-reviewed host recovery resources; never a native action/job."""
    fields = {"version", "operation_id", "plan_sha256", "media_sha256", "repository_bytes", "target_access"}
    if not isinstance(value, dict) or type(value.get("version")) is not int:
        raise ValueError("Invalid reviewed recovery contract")
    version = value["version"]
    if version in (2, 3):
        fields.update({"system_write_quota_bytes", "archive_key_sha256", "archive_key_path"})
        sha(value["archive_key_sha256"])
        from pathlib import Path
        key_path = Path(value["archive_key_path"])
        if not key_path.is_absolute() or str(key_path.resolve()) != str(key_path):
            raise ValueError("Archive key must use a canonical absolute path")
    if version == 3:
        fields |= {"nbd_sha256", "target_logical_bytes"}
        if "hibernate_broker" in value:
            fields.add("hibernate_broker")
            if value["hibernate_broker"] is not True:
                raise ValueError("Invalid native hibernation broker approval")
        if "secondary_operation_id" in value:
            fields.add("secondary_operation_id")
            identifier(value["secondary_operation_id"])
            if value["secondary_operation_id"] == value["operation_id"]:
                raise ValueError("Recovery captures require distinct identities")
    if version == 2:
        fields |= {"snapshot_sha256", "target_logical_sha256", "target_logical_bytes", "nbd_sha256"}
        if "bounded_plan_sha256" in value:
            fields.add("bounded_plan_sha256")
            sha(value["bounded_plan_sha256"])
    if set(value) != fields or version not in (1, 2, 3):
        raise ValueError("Invalid reviewed recovery contract")
    identifier(value["operation_id"])
    sha(value["plan_sha256"])
    sha(value["media_sha256"])
    if version in (1, 3) and value["target_access"] != "read_only":
        raise ValueError("Writable recovery requires an approved restore contract and independent completion receipt")
    if version == 3:
        sha(value["nbd_sha256"])
        size = value["target_logical_bytes"]
        if type(size) is not int or not 1024**2 <= size < 2**63 or size % 512:
            raise ValueError("Invalid approved logical target size")
    if version == 2:
        if value["target_access"] != "restore_write":
            raise ValueError("Version 2 requires explicit restore-only access")
        sha(value["nbd_sha256"])
        sha(value["snapshot_sha256"])
        sha(value["target_logical_sha256"])
        size = value["target_logical_bytes"]
        if type(size) is not int or not 1024**2 <= size < 2**63 or size % 512:
            raise ValueError("Invalid approved logical target size")
    if version in (2, 3):
        quota = value["system_write_quota_bytes"]
        if type(quota) is not int or not 64 * 1024**2 <= quota <= 2 * 1024**3 or quota % 65536:
            raise ValueError("Invalid approved system write quota")
    size = value["repository_bytes"]
    if type(size) is not int or not 1024**2 <= size < 2**63:
        raise ValueError("Invalid approved recovery repository size")
    return dict(value)


def action(platform, value):
    """Validate bounded data before an adapter sees it."""
    if platform not in OPERATIONS or not isinstance(value, dict):
        raise ValueError("Invalid native action")
    op = value.get("operation")
    if op not in OPERATIONS[platform]:
        raise ValueError("Operation unavailable on this platform")
    fields = {
        "launch": {"app"}, "windows": set(), "elements": set(), "click": {"selector"},
        "type": {"selector", "text"}, "scroll": {"selector", "direction"},
        "state": {"selector"}, "screenshot": set(), "logs": set(),
        "assert": {"selector", "operator", "expected"}, "navigate": {"path"},
        "http": {"path", "method"}, "health": {"service"}, "restart": {"service"},
    }[op]
    if set(value) != fields | {"operation"}:
        raise ValueError("Unexpected native action fields")
    for key in fields:
        v = value[key]
        if not isinstance(v, str) or len(v) > 4096 or "\x00" in v:
            raise ValueError("Invalid native action value")
    if "selector" in value and not value["selector"]:
        raise ValueError("Selector required")
    if "app" in value:
        identifier(value["app"])
    if "service" in value:
        identifier(value["service"])
    if "path" in value and (not value["path"].startswith("/") or value["path"].startswith("//")
                            or "\\" in value["path"] or ".." in value["path"]):
        raise ValueError("Only application-relative paths are permitted")
    if op == "assert" and value["operator"] not in ("equal", "contains", "not_equal"):
        raise ValueError("Unsupported assertion")
    if op == "scroll" and value["direction"] not in ("up", "down", "left", "right"):
        raise ValueError("Unsupported scroll direction")
    if op == "http" and value["method"] != "GET":
        raise ValueError("Only approved read-only HTTP requests are supported")
    return dict(value)


def plan(platform, value):
    if not isinstance(value, list) or not 1 <= len(value) <= 50:
        raise ValueError("Native plans require 1 to 50 actions")
    result = [action(platform, item) for item in value]
    if not any(item["operation"] == "assert" for item in result):
        raise ValueError("A behavioral assertion is required")
    return result


def observed_results(actions, results, failed=False):
    """Verify action order and recompute native assertions from observed state."""
    if not isinstance(results, list) or not results or len(results) > len(actions):
        return False
    if not failed and len(results) != len(actions):
        return False
    for index, (item, result) in enumerate(zip(actions, results)):
        if result.get("operation") != item["operation"] or result.get("error"):
            return False
        passed = result.get("passed") is True
        if item["operation"] == "assert":
            expected = {k: item[k] for k in ("selector", "operator", "expected")}
            actual = result.get("actual")
            if result.get("assertion") != expected or not isinstance(actual, str):
                return False
            value = item["expected"]
            measured = {"equal": actual == value, "contains": value in actual,
                        "not_equal": actual != value}[item["operator"]]
            if result.get("passed") is not measured:
                return False
            passed = measured
        if failed and index == len(results) - 1:
            return item["operation"] == "assert" and not passed
        if not passed:
            return False
    return not failed


def diagnostic_catalog(check):
    """Validate optional reviewed vocabulary for temporary behavioral journeys."""
    platform = check["platform"]
    actions = check.get("diagnostic_actions", [])
    assertions = check.get("diagnostic_assertions", {})
    if not isinstance(actions, list) or len(actions) > 30 or not isinstance(assertions, dict):
        raise ValueError("Invalid native diagnostic catalog")
    for item in actions:
        if action(platform, item)["operation"] in ("assert", "restart"):
            raise ValueError("Diagnostic actions must be bounded navigation or interaction")
    for rid, items in assertions.items():
        if rid not in check["requirements"] or not isinstance(items, list) or not 1 <= len(items) <= 10:
            raise ValueError("Invalid native diagnostic requirement")
        for item in items:
            if action(platform, item)["operation"] != "assert" or not item["expected"]:
                raise ValueError("A concrete native diagnostic assertion is required")
