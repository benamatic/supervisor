"""Read-only compatibility for already approved early 0.4.1 observation plans."""
import re
from supervisor import governance, project_contract as cc
from supervisor.intake_assurance import TEXT, array, record

OBSERVATION = record(id=TEXT, description=TEXT,
    kind={"enum": ["literal", "response", "baseline", "change", "unchanged", "continuous_input", "dispatch_trace"]},
    literal={"type": "string"}, terms=array(array(TEXT)), baseline_id={"type": "string"})


def _validate_observation_kinds(kinds, row, observations, methods):
    if not kinds - {"baseline"} or (kinds & {"unchanged", "continuous_input"} and "change" not in kinds):
        raise ValueError("Missing positive effect for " + row["id"])
    if "dispatch_trace" in kinds and sum(o["kind"] in ("response", "literal") for o in observations) < 2:
        raise ValueError("Dispatch trace requires both independent responses for " + row["id"])
    if "continuous_input" in kinds and methods != {"native"}:
        raise ValueError("Continuous input requires native verification")


def _validate_response_groups(kind, terms, key):
    if (
        kind in ("response", "change")
        and not terms
        or kind not in ("response", "change", "baseline")
        and terms
    ):
        raise ValueError("Missing or misplaced effect concepts: " + key)
    for group in terms:
        if not group or any(
            not re.search(r"[^\W\d_]", t)
            or t.strip().casefold()
            in {"ok", "true", "false", "hello", "success", "error", "pass", "placeholder", "test"}
            for t in group
        ):
            raise ValueError("Require discriminating product concepts for " + key)


def validate_plan(contract, digest, oracle):
    """Validate new plans without changing the meaning of approved v1 effects."""
    from supervisor.functional_qa import _oracle_methods
    rows = {r["id"]: r for r in cc.required_criteria(contract)}
    seen = set()
    if oracle["scope_digest"] != digest:
        raise ValueError("QA oracle scope mismatch")
    for plan in oracle["criteria"]:
        row = rows.pop(plan["criterion_id"], None)
        if (not row or plan["target_key"] != row["target_key"] or plan["expected_sha256"] != governance.digest(row)
                or plan["owner"] != "qa" or plan["sprint_id"] != row["sprint_id"]
                or plan["checkpoint"] != row["checkpoint"] or plan.get("defer_until") != row.get("defer_until")):
            raise ValueError("QA plan criterion, target or checkpoint mismatch")
        methods = set(plan["methods"])
        if not methods or not methods <= set(_oracle_methods(row)) or ("native" in methods and len(methods) != 1):
            raise ValueError("Unsupported or ambiguous methods for " + row["id"])
        observations = plan["required_observations"]
        kinds = {o["kind"] for o in observations}
        _validate_observation_kinds(kinds, row, observations, methods)
        baselines = set()
        for o in observations:
            cc._validate(o, OBSERVATION)
            key, kind = o["id"], o["kind"]
            if key in seen:
                raise ValueError("Duplicate observation " + key)
            seen.add(key)
            if (kind == "literal") != bool(o["literal"]) or o["literal"] not in row["expected"]:
                raise ValueError("Literal must be explicitly bound by the criterion: " + key)
            if kind in ("change", "unchanged"):
                if o["baseline_id"] not in baselines:
                    raise ValueError("Missing earlier baseline for " + key)
            elif o["baseline_id"]:
                raise ValueError("Unexpected baseline reference " + key)
            if kind == "baseline":
                baselines.add(key)
            terms = o["terms"]
            _validate_response_groups(kind, terms, key)
    if rows:
        raise ValueError("Missing QA coverage for " + ", ".join(rows))
    return oracle


def _missing_trace(observations):
    # The current observers supply snapshots and output, not independent event traces.
    for observation in observations:
        if observation["kind"] == "continuous_input":
            return "Continuous native input trace unavailable; snapshots cannot establish absence of transient input"
        if observation["kind"] == "dispatch_trace":
            return "Independent ordered dispatch trace unavailable; response text cannot prove consent at dispatch"


def _validate_requests(action, effects, index):
    for item in action.get("requests", [action]):
        if item.get("operator") != "equal":
            continue
        if item["operation"] == "assert":
            effects.append((index, item["selector"], item["expected"]))
        elif item["operation"] == "http_assert" and "expected_body" in item:
            effects.append((index, item["path"], item["expected_body"]))


def _select_checks(scenario, step):
    checks = [a for a in scenario["assertions"] if a["step_id"] == step["id"]]
    if not any(
        a["source"] == "exit_code"
        and a["operator"] == "equals"
        and type(a["expected"]) is int
        and 0 <= a["expected"] <= 125
        for a in checks
    ):
        raise ValueError("Require bounded normal exit for each protected step")
    return checks


def _validate_value(value, kind, key, o, matches):
    if not isinstance(value, str) or (kind != "baseline" and not value.strip()):
        raise ValueError("Missing measured product response for " + key)
    if kind == "literal" and value != o["literal"]:
        raise ValueError("Changed prescribed literal " + key)
    if not matches(value, o["terms"]):
        raise ValueError("Output does not establish approved concepts for " + key)


def _plan_selection(required, scenario):
    """Bind each approved effect to one exact, ordered product measurement."""
    if len(scenario["criterion_keys"]) != 1:
        raise ValueError("Use one independent scenario per protected target")
    missing = _missing_trace(required.values())
    if missing:
        raise ValueError(missing)
    effects = []
    if scenario["method"] == "native" and "actions" not in scenario:
        for assertion in scenario["assertions"]:
            if assertion.get("operator") == "equal":
                effects.append((0, "probe", assertion["expected"]))
    elif "actions" in scenario:
        for index, action in enumerate(scenario["actions"]):
            _validate_requests(action, effects, index)
    else:
        for index, step in enumerate(scenario.get("steps", [])):
            checks = _select_checks(scenario, step)
            sources = set()
            for a in checks:
                if a["criterion_keys"] != scenario["criterion_keys"]:
                    raise ValueError("Protected assertion target mismatch")
                if a["source"] not in ("stdout", "file") or a["operator"] != "equals":
                    continue
                source = (("file", a["relative_path"]) if a["source"] == "file"
                          else ("stdout", governance.digest([step["argv"], step["cwd"]])))
                if source in sources:
                    raise ValueError("Duplicate measurement cannot discharge distinct observations")
                sources.add(source)
                effects.append((index, source, a["expected"]))
    if len(effects) != len(required):
        raise ValueError("Each protected observation requires its own exact product output in plan order")

    def matches(value, groups):
        return all(any(re.search(r"(?<!\w)" + re.escape(t.strip()) + r"(?!\w)", value, re.I)
                       for t in group) for group in groups)
    baselines = {}

    def validate_source():
        if isinstance(source, tuple) and source[0] == "stdout" and index <= prior + 1:
            raise ValueError("Run the operation between independent reads for " + key)
        if kind == "change" and (before == value or matches(before, o["terms"])):
            raise ValueError("No independently observable positive change for " + key)
        if kind == "unchanged" and before != value:
            raise ValueError("Expected complete unchanged state for " + key)

    for (key, o), (index, source, value) in zip(required.items(), effects):
        kind = o["kind"]
        _validate_value(value, kind, key, o, matches)
        if kind == "baseline":
            baselines[key] = index, source, value
        if kind in ("change", "unchanged"):
            prior, original, before = baselines[o["baseline_id"]]
            if prior >= index or original != source:
                raise ValueError("Require ordered same-source evidence for " + key)
            validate_source()
