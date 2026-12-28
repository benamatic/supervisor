"""Conservative reuse planning for ordinary project check commands."""
from pathlib import Path
import hashlib
import json
import change_qa
import governance as gov
import project_runner
import codex_access


def compatible_row(a, cfg, required, group, row, plan):
    """Validate a retained command against its original plan and closed inputs."""
    ref = row.get("reused_from")
    if not ref:
        return False
    path = Path(ref["path"]).resolve()
    if path.name != group + ".json":
        return False
    document = _verified_summary(path, ref["sha256"])
    if document is None:
        return False
    codex_access.project_check_evidence(path, path.parent.parent)
    original_plan, plan_hash = _original_plan_record(path.parent / "project-qa-plan.json")
    index = row["check_index"]
    original = next((r for r in document["results"] if r.get("check_index") == index), {})
    if ("reused_from" in original or original != {k: v for k, v in row.items() if k != "reused_from"}
            or original_plan.get("configuration_sha256") != plan.get("configuration_sha256")
            or plan.get("configuration_sha256") != project_runner.check_configuration(cfg)):
        return False
    rule = (change_qa.policy(cfg).get("command_groups") or {}).get(f"{group}-{index}", {})
    if not isinstance(rule, dict):
        return False
    mappings = change_qa.derived_mappings(cfg, required, (cfg.get("protected_suite") or {}).get("checks", []))
    return _compatible_inputs(cfg, required, group, original, original_plan, plan, plan_hash, rule, mappings)


def _verified_summary(path, expected):
    raw = path.read_bytes()
    return json.loads(raw.decode("utf-8")) if hashlib.sha256(raw).hexdigest() == expected else None


def _original_plan_record(path):
    raw = path.read_bytes()
    return json.loads(raw.decode("utf-8-sig")), hashlib.sha256(raw).hexdigest()


def _compatible_inputs(cfg, required, group, row, original_plan, plan, plan_hash, rule, mappings):
    """Evaluate a row from the already validated immutable group and plan."""
    index = row.get("check_index")
    commands = cfg.get(group, [])
    ids = rule.get("requirements", [])
    if (type(index) is not int or not 0 <= index < len(commands) or not ids or any(r not in required for r in ids)
            or rule.get("command_sha256") != gov.digest(commands[index])
            or row.get("project_command") != commands[index] or row.get("exit_code") != 0
            or row.get("worker_error") or row.get("collection_error")):
        return False
    old = change_qa.boundary(cfg, {"requirement_ids": ids, "command": commands[index]}, required,
                             original_plan["files"], plan["configuration_sha256"], mappings)
    new = change_qa.boundary(cfg, {"requirement_ids": ids, "command": commands[index]}, required,
                             plan["files"], plan["configuration_sha256"], mappings)
    if not old or old != new:
        return False
    worker = _verified_summary(Path(row["worker_record"]), row.get("worker_record_sha256"))
    return bool(worker and worker.get("candidate") == original_plan["candidate"]
                and worker.get("plan_sha256") == plan_hash
                and worker.get("worker_released") is True and worker.get("exit_code") == 0
                and not worker.get("collection_error") and worker.get("command") == commands[index])


def merge_rows(a, summary, reusable, group):
    """Publish a complete summary with explicit original per-command ancestry."""
    document = a.load_json(summary)
    rows = {r["check_index"]: r for r in document["results"]}
    for (name, index), item in reusable.items():
        if name == group and index not in rows:
            rows[index] = dict(item["row"], reused_from=item["origin"])
    document["results"] = [rows[i] for i in sorted(rows)]
    document["executed_count"] = len(document["results"]) - sum("reused_from" in r for r in document["results"])
    document["reused_count"] = sum("reused_from" in r for r in document["results"])
    document["unexecuted_count"] = document["requested_count"] - len(rows)
    a.write_json(summary, document)
    return document["results"]
