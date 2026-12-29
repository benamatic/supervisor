"""Canonical contract and common protocol validation."""
from __future__ import annotations

import copy
import hashlib
import json
import math
import os
import re
from pathlib import Path
from urllib.parse import urlsplit

from supervisor import governance


def unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"duplicate JSON key: {key}")
        result[key] = value
    return result


def read_json(path):
    def invalid(value):
        raise ValueError(f"invalid JSON number: {value}")
    return json.loads(Path(path).read_bytes(), object_pairs_hook=unique_object,
                      parse_constant=invalid)


def _check_length(value, schema, path):
    if len(value) < schema.get("minLength", 0) or (schema.get("minLength", 0) and not value.strip()):
        raise ValueError(f"{path}: empty text")
    if "maxLength" in schema and len(value) > schema["maxLength"]:
        raise ValueError(f"{path}: text exceeds maximum length")
    if any(ord(c) < 32 and c not in "\n\r\t" for c in value):
        raise ValueError(f"{path}: control character")


def _validate_number(value, path, schema):
    if type(value) is float and not math.isfinite(value):
        raise ValueError(f"{path}: nonfinite number")
    if type(value) in (int, float) and "minimum" in schema and value < schema["minimum"]:
        raise ValueError(f"{path}: below minimum")
    if type(value) in (int, float) and "maximum" in schema and value > schema["maximum"]:
        raise ValueError(f"{path}: above maximum")


def _validate(value, schema, path="$"):
    if "anyOf" in schema:
        for option in schema["anyOf"]:
            try:
                _validate(value, option, path)
                return
            except ValueError:
                continue
        raise ValueError(f"{path}: no permitted type/value")
    types = {"object": dict, "array": list, "string": str, "integer": int,
             "boolean": bool, "null": type(None), "number": (int, float)}
    if "type" in schema:
        expected = types[schema["type"]]
        if type(value) not in (expected if isinstance(expected, tuple) else (expected,)):
            raise ValueError(f"{path}: expected {schema['type']}")
    if "const" in schema and value != schema["const"]:
        raise ValueError(f"{path}: invalid constant")
    if "enum" in schema and value not in schema["enum"]:
        raise ValueError(f"{path}: invalid value")
    if isinstance(value, str):
        _check_length(value, schema, path)
        if "pattern" in schema and not re.fullmatch(schema["pattern"], value):
            raise ValueError(f"{path}: invalid format")
    _validate_number(value, path, schema)
    if isinstance(value, list):
        if "maxItems" in schema and len(value) > schema["maxItems"]:
            raise ValueError(f"{path}: too many items")
        if len(value) < schema.get("minItems", 0):
            raise ValueError(f"{path}: too few items")
        for index, item in enumerate(value):
            _validate(item, schema.get("items", {}), f"{path}/{index}")

    def validate_members():
        if isinstance(value, dict):
            properties = schema.get("properties", {})
            missing = set(schema.get("required", [])) - value.keys()
            extra = value.keys() - properties.keys()
            if missing:
                raise ValueError(f"{path}: missing {sorted(missing)}")
            if extra and schema.get("additionalProperties") is False:
                raise ValueError(f"{path}: unknown fields {sorted(extra)}")
            for key, item in value.items():
                if key in properties:
                    _validate(item, properties[key], f"{path}/{key}")
                elif isinstance(schema.get("additionalProperties"), dict):
                    _validate(item, schema["additionalProperties"], f"{path}/{key}")

    validate_members()


def validate_message(name, value):
    schema_path = Path(__file__).parent / "schemas" / (name + ".json")
    schema = read_json(schema_path)
    _validate(value, schema)
    governance.canonical(value)
    return value


def _validate_project(project):
    if "root" in project and not os.path.isabs(project["root"]):
        raise ValueError("source root must be absolute")
    if "repository" in project:
        url = urlsplit(project["repository"]["url"])
        if (
            url.scheme != "https"
            or url.netloc != "github.com"
            or url.query
            or url.fragment
            or len(url.path.strip("/").split("/")) != 2
        ):
            raise ValueError("expected canonical GitHub repository URL")
    if "delivery" in project:
        project["delivery"].setdefault("targets", [])


def validate_contract(value):
    value = copy.deepcopy(value)
    validate_message("project_contract_v2" if isinstance(value, dict) and value.get("schema_version") == 2
                     else "project_contract", value)
    project = value["project"]
    if project["mode"] == "existing" and not project.get("root"):
        raise ValueError("existing source root required")
    _validate_project(project)
    from supervisor.project_scope import canonical_scope
    authority = value["authority"]
    for key, default in (
        ("editable_paths", ["."]), ("excluded_paths", []),
        ("opaque_tracked_secrets", False), ("external_actions", []),
        ("destructive_actions", []),
    ):
        authority.setdefault(key, default)
    authority["editable_paths"] = canonical_scope(authority["editable_paths"])
    if authority["excluded_paths"]:
        authority["excluded_paths"] = canonical_scope(authority["excluded_paths"])
    for key in ("context", "constraints", "assumptions", "unknowns", "prerequisites"):
        value.setdefault(key, [])
    known = _validate_requirements(value) if "requirements" in value else _validate_legacy(value)
    for unknown in value["unknowns"]:
        unknown.setdefault("applies_to", [])
        unknown.setdefault("owner", "engineering")
        unknown.setdefault("consequential", False)
    for item in value["unknowns"] + value["prerequisites"]:
        if not set(item["applies_to"]) <= known:
            raise ValueError("unknown requirement reference in applies_to: " + ", ".join(sorted(set(item["applies_to"]) - known)) + ". Use exact IDs or [] for global scope.")
    return value


def requirements(contract):
    if "requirements" in contract:
        return contract["requirements"]
    return [o for s in contract["roadmap"] for o in s["outcomes"]]


def _validate_requirements(value):
    if value["project"].get("qa_policy") not in ("disabled", "verification_required", "final_with_disclosed_gaps"):
        raise ValueError("Criteria contracts require the reviewed final QA policy")
    known = set()
    for requirement in value["requirements"]:
        for item in (requirement, *requirement["acceptance"]):
            if item["id"] in known:
                raise ValueError("Duplicate requirement or criterion ID: " + item["id"])
            known.add(item["id"])
        for criterion in requirement["acceptance"]:
            criterion.setdefault("target", {"platform": "any"})
    return known


def _validate_legacy(value):
    sprints, outcomes, criteria = set(), set(), set()
    order = {sprint["id"]: i for i, sprint in enumerate(value["roadmap"])}
    for sprint in value["roadmap"]:
        sprint_id = sprint["id"]
        if sprint_id in sprints:
            raise ValueError(f"duplicate sprint {sprint_id}")
        dependencies = sprint.setdefault("depends_on", [])
        if len(set(dependencies)) != len(dependencies) or not set(dependencies) <= sprints:
            raise ValueError(f"invalid earlier dependencies for {sprint_id}")
        sprints.add(sprint_id)
        demonstrable = False
        for outcome in sprint["outcomes"]:
            if outcome["id"] in outcomes:
                raise ValueError(f"duplicate outcome {outcome['id']}")
            outcomes.add(outcome["id"])
            for criterion in outcome["acceptance"]:
                cid = criterion["id"]
                if cid in criteria:
                    raise ValueError(f"duplicate criterion {cid}")
                criteria.add(cid)
                criterion.setdefault("target", {"platform": "any"})
                checkpoint = criterion.setdefault("checkpoint", "sprint")
                if checkpoint == "sprint":
                    demonstrable = True
                    if "defer_until" in criterion or "defer_reason" in criterion:
                        raise ValueError(f"sprint criterion {cid} cannot defer")
                else:
                    if not criterion.get("defer_reason"):
                        raise ValueError(f"final criterion {cid} needs a reason")
                    until = criterion.get("defer_until")
                    if until is not None and order.get(until, -1) < order[sprint_id]:
                        raise ValueError(f"invalid deferral for {cid}")
        if not demonstrable:
            raise ValueError(f"sprint {sprint_id} has no sprint criterion")
    return sprints | outcomes | criteria


def canonical_bytes(value):
    return governance.canonical(validate_contract(value))


def contract_sha256(value):
    return hashlib.sha256(canonical_bytes(value)).hexdigest()


def required_criteria(contract):
    contract = validate_contract(contract)
    # Never include an adopted allocation in the definition hashed for independent QA.
    owners = {o["id"]: s["id"] for s in contract.get("roadmap", []) for o in s["outcomes"]}
    result = []
    for outcome in requirements(contract):
        for criterion in outcome["acceptance"]:
            target = criterion["target"]
            result.append({
                "checkpoint": "final", **criterion, "outcome_id": outcome["id"],
                "sprint_id": owners.get(outcome["id"]),
                "target_key": "any" if target == {"platform": "any"} else governance.digest(target),
            })
    return result


def criterion_key(criterion):
    return governance.canonical([criterion["id"], criterion["target_key"]]).decode()


def assignment_header(binding, binding_ref):
    validate_message("assignment_binding", binding)
    keys = ("schema_version", "assignment_id", "project_id", "contract_sha256",
            "sprint_id", "operation_id", "attempt_no", "parent_assignment_id",
            "department", "purpose")
    return {**{key: binding[key] for key in keys},
            "candidate_manifest_sha256": (binding["candidate"] or {}).get("manifest_sha256"),
            "binding_ref": binding_ref}


def validate_result_binding(binding, result):
    for key in ("schema_version", "assignment_id", "project_id", "contract_sha256",
                "sprint_id", "operation_id"):
        if result.get(key) != binding[key]:
            raise ValueError(f"result binding mismatch: {key}")
    expected = (binding["candidate"] or {}).get("manifest_sha256")
    if result.get("candidate_manifest_sha256") != expected:
        raise ValueError("result candidate mismatch")
    return result


def model_schema(schema):
    """Adapt the host contract to the structured-output transport's required fields."""
    schema = copy.deepcopy(schema)
    schema.pop("$schema", None)
    if "const" in schema:
        value = schema.pop("const")
        schema["enum"] = [value]
        if value is None:
            schema["type"] = "null"
        else:
            schema["type"] = {str: "string", int: "integer", bool: "boolean"}[type(value)]
    if "enum" in schema and "type" not in schema:
        schema["type"] = "string"
    if "anyOf" in schema:
        schema["anyOf"] = [model_schema(item) for item in schema["anyOf"]]
    if schema.get("type") == "object":
        properties = schema.get("properties", {})
        required = set(schema.get("required", []))
        for name, spec in properties.items():
            adapted = model_schema(spec)
            properties[name] = adapted if name in required else {
                "anyOf": [adapted, {"type": "null"}]}
        schema["properties"] = properties
        schema["required"] = list(properties)
        schema["additionalProperties"] = False
    if "items" in schema:
        schema["items"] = model_schema(schema["items"])
    return schema


def model_value(value, schema):
    """Remove transport-null placeholders for optional host fields only."""
    if "anyOf" in schema:
        for option in schema["anyOf"]:
            try:
                normalized = model_value(value, option)
                _validate(normalized, option)
                return normalized
            except ValueError:
                continue
        return value
    if isinstance(value, dict):
        properties = schema.get("properties", {})
        required = set(schema.get("required", []))
        return {key: model_value(item, properties.get(key, {}))
                for key, item in value.items()
                if item is not None or key in required or key not in properties}
    if isinstance(value, list):
        return [model_value(item, schema.get("items", {})) for item in value]
    return value
