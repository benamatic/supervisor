"""Restricted native QA data contracts. Requests never contain commands."""
import hashlib
import json
import re
import fnmatch

PLATFORMS = ("windows", "linux", "web", "android", "ios")
OPERATIONS = {
    "windows": {"app_close", "wait", "launch", "windows", "elements", "click", "double_click", "right_click", "move", "key", "drag", "type", "scroll", "state", "screenshot", "logs", "assert"},
    "linux": {"wait", "launch", "windows", "elements", "click", "type", "scroll", "state", "screenshot", "logs", "assert"},
    "web": {"navigate", "viewport", "click", "type", "state", "screenshot", "logs", "assert", "http", "http_assert", "http_parallel_assert", "health", "restart", "reset", "authenticate"},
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

    def validate_archive_size(version):
        nonlocal size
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

    validate_archive_size(version)
    size = value["repository_bytes"]
    if type(size) is not int or not 1024**2 <= size < 2**63:
        raise ValueError("Invalid approved recovery repository size")
    return dict(value)


def validate_basic_auth(auth):
    if (not isinstance(auth, dict) or set(auth) != {"username", "password"}
            or any(not isinstance(v, str) or not 1 <= len(v) <= 256 or any(c in v for c in "\r\n\x00")
                   for v in auth.values()) or ":" in auth["username"]):
        raise ValueError("Invalid bounded local test credentials")


def _select_fields(op, value, fields):
    if op == "authenticate":
        validate_basic_auth({key: value.get(key) for key in ("username", "password")})
    if op == "http_assert" and "method" in value:
        fields |= {"method"}
    if op in ("http", "http_assert") and "json_body" in value:
        fields |= {"json_body", "method"}
    if op == "http_assert" and ("expected_body" in value or "operator" in value):
        fields |= {"expected_body", "operator"}
    return fields


def _check_fields(fields, value):
    for key in fields:
        v = value[key]
        if key == "basic_auth":
            continue
        if key == "width":
            if type(v) is not int or not 320 <= v <= 1920:
                raise ValueError("Require a browser viewport width of 320 to 1920 CSS pixels")
        elif key == "expected_status":
            if type(v) is not int or not 100 <= v <= 599:
                raise ValueError("Invalid expected HTTP status")
        elif not isinstance(v, str) or len(v) > 4096 or "\x00" in v:
            raise ValueError("Invalid native action value")


def _validate_selector(op, value):
    if op == "wait" and value["seconds"] not in {str(n) for n in range(1, 11)}:
        raise ValueError("Wait requires one to ten seconds")
    if "selector" in value and not value["selector"]:
        raise ValueError("Selector required")


def _validate_path(value, op):
    if "path" in value and (
        not value["path"].startswith("/")
        or value["path"].startswith("//")
        or "\\" in value["path"]
        or ".." in value["path"]
    ):
        raise ValueError("Only application-relative paths are permitted")
    if op == "assert" and value["operator"] not in ("equal", "contains", "not_equal"):
        raise ValueError("Unsupported assertion")


def _validate_input(op, value):
    if op == "scroll" and value["direction"] not in ("up", "down", "left", "right"):
        raise ValueError("Unsupported scroll direction")
    if op == "key" and value["key"] not in {
        "tab",
        "enter",
        "escape",
        "backspace",
        "up",
        "down",
        "left",
        "right",
        "home",
        "end",
        "ctrl+a",
        "ctrl+c", "ctrl+v", "ctrl+z",
        "ctrl+y",
        "shift+tab", "space", *"0123456789.+-*/=",
    }:
        raise ValueError("Guest key is unavailable")
    if op == "drag" and (not value["selector"] or not value["destination"]):
        raise ValueError("Drag requires visible source and destination selectors")


def _validate_http(op, value):
    if op in ("http", "http_assert") and "method" in value:
        method = value["method"]
        if method not in ("GET", "POST", "PUT", "DELETE") or (
            method in ("POST", "PUT") and "json_body" not in value
        ):
            raise ValueError("Unsupported bounded HTTP request")
        if "json_body" in value:
            if method not in ("POST", "PUT", "DELETE") or len(value["json_body"]) > 4096:
                raise ValueError("Invalid HTTP request body")
            parsed = json.loads(value["json_body"])
            if not isinstance(parsed, dict):
                raise ValueError("HTTP request body must be a JSON object")


def action(platform, value):
    """Validate bounded data before an adapter sees it."""
    if platform not in OPERATIONS or not isinstance(value, dict):
        raise ValueError("Invalid native action")
    value = dict(value)
    for key in ("json_body", "basic_auth", "method"):
        if value.get(key) is None:
            value.pop(key, None)
    op = value.get("operation")
    if op not in OPERATIONS[platform]:
        raise ValueError("Operation unavailable on this platform")
    fields = {
        "app_close": set(), "wait": {"seconds"},
        "launch": {"app"}, "windows": set(), "elements": set(), "click": {"selector"},
        "key": {"selector", "key"},
        "double_click": {"selector"}, "right_click": {"selector"}, "move": {"selector"},
        "scroll": {"selector", "direction"},
        "drag": {"selector", "destination"},
        "type": {"selector", "text"},
        "state": {"selector"}, "screenshot": set(), "logs": set(),
        "assert": {"selector", "operator", "expected"}, "navigate": {"path"}, "viewport": {"width"},
        "http": {"path", "method"}, "http_assert": {"path", "expected_status"},
        "http_parallel_assert": {"requests"},
        "health": {"service"}, "restart": {"service"}, "reset": set(), "authenticate": {"username", "password"},
    }[op]

    def validate_requests(op):
        requests = value.get("requests")
        if (
            set(value) != {"operation", "requests"}
            or not isinstance(requests, list)
            or not 2 <= len(requests) <= 4
        ):
            raise ValueError("Parallel HTTP requires two to four bounded assertions")
        normalized = []
        for request in requests:
            if not isinstance(request, dict) or request.get("operation") != "http_assert":
                raise ValueError("Parallel HTTP requires HTTP assertions")
            normalized.append(action(platform, request))
        return {"operation": op, "requests": normalized}

    if op == "http_parallel_assert":
        return validate_requests(op)
    if op in ("http", "http_assert") and "basic_auth" in value:
        fields |= {"basic_auth"}
        validate_basic_auth(value["basic_auth"])
    fields = _select_fields(op, value, fields)
    if set(value) != fields | {"operation"}:
        raise ValueError("Unexpected native action fields")
    _check_fields(fields, value)
    _validate_selector(op, value)
    if "app" in value:
        identifier(value["app"])
    if "service" in value:
        identifier(value["service"])
    if "path" in value:
        from urllib.parse import unquote, urlsplit
        parts = urlsplit(value["path"])
        decoded = unquote(parts.path)
        if parts.scheme or parts.netloc or decoded.startswith("//") or "\\" in decoded or ".." in decoded:
            raise ValueError("Only application-relative paths are permitted")
    _validate_path(value, op)
    if op == "http_assert" and "operator" in value:
        if value["operator"] not in ("equal", "contains", "not_equal", "json_contains"):
            raise ValueError("Unsupported HTTP assertion")
        if value["operator"] == "json_contains":
            if not _json_projection(value["expected_body"], expected=True):
                raise ValueError("Expected a bounded nonempty JSON object projection")
    _validate_input(op, value)
    _validate_http(op, value)
    return dict(value)


def plan(platform, value):
    if not isinstance(value, list) or not 1 <= len(value) <= 50:
        raise ValueError("Native plans require 1 to 50 actions")
    result = [action(platform, item) for item in value]
    if not any(item["operation"] in ("assert", "http_assert", "http_parallel_assert") for item in result):
        raise ValueError("A behavioral assertion is required")
    return result


def _json_projection(text, *, expected=False):
    """Parse bounded JSON without duplicate keys or non-finite numbers."""
    import math
    if not isinstance(text, str) or len(text) > (4096 if expected else 16000):
        return None
    def pairs(items):
        obj = {}
        for key, value in items:
            if key in obj:
                raise ValueError("Duplicate JSON key")
            obj[key] = value
        return obj
    def valid(value, depth=0):
        if depth > 32:
            return False
        if isinstance(value, dict):
            return all(valid(v, depth + 1) for v in value.values())
        if isinstance(value, list):
            return all(valid(v, depth + 1) for v in value)
        return not isinstance(value, float) or math.isfinite(value)
    try:
        value = json.loads(text, object_pairs_hook=pairs)
        if not isinstance(value, (dict, list)) or expected and not value or not valid(value):
            return None
        return value
    except (ValueError, RecursionError, OverflowError):
        return None


def _json_contains(actual, expected):
    if isinstance(expected, dict):
        if isinstance(actual, list):
            return any(_json_contains(item, expected) for item in actual if isinstance(item, dict))
        return isinstance(actual, dict) and all(
            key in actual and _json_contains(actual[key], value) for key, value in expected.items())
    if isinstance(expected, list):
        return isinstance(actual, list) and len(actual) == len(expected) and all(
            _json_contains(a, e) for a, e in zip(actual, expected))
    return type(actual) is type(expected) and actual == expected


def http_assertion_result(item, result):
    """Recompute a bounded same-origin GET assertion from actual HTTP fields."""
    status = result.get("status")
    if type(status) is not int or not 100 <= status <= 599 or result.get("error"):
        return None
    if "expected_body" not in item:
        return status == item["expected_status"]
    actual = result.get("body")
    if not isinstance(actual, str) or result.get("body_complete") is not True:
        return None
    expected = item["expected_body"]
    if item["operator"] == "json_contains":
        actual_json, expected_json = _json_projection(actual), _json_projection(expected, expected=True)
        if expected_json is None:
            return None
        return status == item["expected_status"] and actual_json is not None and _json_contains(actual_json, expected_json)
    body_matches = {"equal": actual == expected, "contains": expected in actual,
                    "not_equal": actual != expected}[item["operator"]]
    return status == item["expected_status"] and body_matches


def parallel_assertion_result(item, result):
    observations = result.get("responses")
    if not isinstance(observations, list) or len(observations) != len(item["requests"]):
        return None
    if any(not isinstance(response, dict) for response in observations):
        return None
    requests = item["requests"]
    # Identical concurrent requests can finish in either order. Only in this
    # case may their responses be matched as a multiset.
    signatures = [{key: request.get(key) for key in ("path", "method", "json_body", "basic_auth")} for request in requests]
    if all(signature == signatures[0] for signature in signatures):
        from itertools import permutations
        outcomes = [[http_assertion_result(request, response) for request, response in zip(requests, ordering)]
                    for ordering in permutations(observations)]
        if any(all(value is True for value in outcome) for outcome in outcomes):
            return True
        return None if any(all(value is not False for value in outcome) for outcome in outcomes) else False
    verdicts = [http_assertion_result(request, response) for request, response in zip(requests, observations)]
    return None if any(value is None for value in verdicts) else all(verdicts)


def _invalid_results(results, actions):
    return not isinstance(results, list) or not results or len(results) > len(actions)


def _assertion_mismatch(result, expected, measured):
    return result.get("assertion") != expected or measured is None or result.get("passed") is not measured


def observed_results(actions, results, failed=False):
    """Verify action order and recompute native assertions from observed state."""
    if _invalid_results(results, actions):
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
        elif item["operation"] == "http_assert":
            expected = {k: v for k, v in item.items() if k != "operation"}
            measured = http_assertion_result(item, result)
            if _assertion_mismatch(result, expected, measured):
                return False
            passed = measured
        elif item["operation"] == "http_parallel_assert":
            measured = parallel_assertion_result(item, result)
            if result.get("assertion") != item["requests"] or measured is None or result.get("passed") is not measured:
                return False
            passed = measured
        if failed and index == len(results) - 1:
            return item["operation"] in ("assert", "http_assert", "http_parallel_assert") and not passed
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
        if action(platform, item)["operation"] in ("assert", "http_assert", "http_parallel_assert", "restart", "reset"):
            raise ValueError("Diagnostic actions must be bounded navigation or interaction")
    for rid, items in assertions.items():
        if rid not in check["requirements"] or not isinstance(items, list) or not 1 <= len(items) <= 10:
            raise ValueError("Invalid native diagnostic requirement")
        for item in items:
            if action(platform, item)["operation"] != "assert" or not item["expected"]:
                raise ValueError("A concrete native diagnostic assertion is required")
