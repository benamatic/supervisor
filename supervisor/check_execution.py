"""Conservative reuse planning for ordinary project check commands."""
from pathlib import Path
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
    if path.name != group + ".json" or a.sha_file(path) != ref["sha256"]:
        return False
    codex_access.project_check_evidence(path, path.parent.parent)
    original_plan = a.load_json(path.parent / "project-qa-plan.json")
    index = row["check_index"]
    original = next((r for r in a.load_json(path)["results"] if r.get("check_index") == index), {})
    if ("reused_from" in original or original != {k: v for k, v in row.items() if k != "reused_from"}
            or original_plan.get("configuration_sha256") != plan.get("configuration_sha256")
            or plan.get("configuration_sha256") != project_runner.check_configuration(cfg)):
        return False
    commands = cfg.get(group, [])
    rule = (change_qa.policy(cfg).get("command_groups") or {}).get(f"{group}-{index}", {})
    ids = rule.get("requirements", [])
    if (not 0 <= index < len(commands) or not ids or any(r not in required for r in ids)
            or rule.get("command_sha256") != gov.digest(commands[index])
            or row.get("project_command") != commands[index] or row.get("exit_code") != 0
            or row.get("worker_error") or row.get("collection_error")):
        return False
    rows = change_qa.derived_mappings(cfg, required, (cfg.get("protected_suite") or {}).get("checks", []))
    old = change_qa.boundary(cfg, {"requirement_ids": ids, "command": commands[index]}, required,
                             original_plan["files"], plan["configuration_sha256"], rows)
    new = change_qa.boundary(cfg, {"requirement_ids": ids, "command": commands[index]}, required,
                             plan["files"], plan["configuration_sha256"], rows)
    worker_path = Path(row["worker_record"])
    worker = a.load_json(worker_path)
    return bool(old and old == new and a.sha_file(worker_path) == row.get("worker_record_sha256")
                and worker.get("candidate") == original_plan["candidate"]
                and worker.get("worker_released") is True and worker.get("exit_code") == 0
                and not worker.get("collection_error") and worker.get("command") == commands[index])


def reusable_commands(a, cfg, root, state, required, target):
    """Return verified prior rows indexed by group and command index.

    Only accepted results with a complete reviewed input boundary qualify.
    The original worker and its full evidence are validated before reuse.
    """
    if cfg.get("check_artifacts") or (cfg.get("change_qa") or {}).get("mode") != "targeted":
        return {}
    policy = change_qa.policy(cfg)
    groups = policy.get("command_groups", {})
    rows = change_qa.derived_mappings(cfg, required, (cfg.get("protected_suite") or {}).get("checks", []))
    if not groups or any(not rows.get(r, {}).get("complete") or not rows[r].get("paths") for r in required):
        return {}
    configuration = project_runner.check_configuration(cfg)
    result = {}
    for decision in reversed(state.get("decisions", [])):
        if decision.get("outcome") != "accepted":
            continue
        cycle = (Path(root) / "runs" / decision["cycle_id"]).resolve()
        if cycle.parent != (Path(root) / "runs").resolve():
            continue
        plan_path = cycle / "evidence/project-qa-plan.json"
        try:
            plan = a.load_json(plan_path)
            if (plan.get("configuration_sha256") != configuration or plan.get("candidate") != decision.get("checkpoint")
                    ):
                continue
            old_files = plan["files"]
            if change_qa.select(cfg, required, (cfg.get("protected_suite") or {}).get("checks", []),
                                old_files, target["files"])["fallback"]:
                continue
            for group in ("validation_commands", "test_commands"):
                ref = decision.get("validation", {}).get(group)
                if not ref:
                    continue
                path = Path(ref["path"]).resolve()
                if path != cycle / "evidence" / (group + ".json") or a.sha_file(path) != ref["sha256"]:
                    continue
                codex_access.project_check_evidence(path, cycle)
                document = a.load_json(path)
                if any(document.get(k) != plan["candidate"].get(k) for k in ("source_id", "tree_id")):
                    continue
                for row in document["results"]:
                    if row.get("reused_from"):
                        continue  # Find the original execution in its own accepted cycle.
                    i = row.get("check_index")
                    if type(i) is not int or (group, i) in result:
                        continue
                    commands = cfg.get(group, [])
                    rule = groups.get(f"{group}-{i}", {})
                    if not 0 <= i < len(commands) or not isinstance(rule, dict):
                        continue
                    ids = rule.get("requirements", [])
                    if (not ids or any(r not in required for r in ids)
                            or rule.get("command_sha256") != gov.digest(commands[i])
                            or row.get("project_command") != commands[i] or row.get("exit_code") != 0
                            or row.get("worker_error") or row.get("collection_error") or not row.get("worker_record")):
                        continue
                    deps, scopes = change_qa.dependency_inputs(ids, rows)
                    if not deps <= rows.keys() or any(not rows[r].get("complete") or not rows[r].get("paths") for r in deps):
                        continue
                    if any(old_files.get(p) != target["files"].get(p) for p in old_files.keys() | target["files"].keys()
                           if any(change_qa.matches(p, s) for s in scopes)):
                        continue
                    worker_path = Path(row["worker_record"])
                    if a.sha_file(worker_path) != row.get("worker_record_sha256"):
                        continue
                    worker = a.load_json(worker_path)
                    if (worker.get("candidate") != plan["candidate"] or worker.get("worker_released") is not True
                            or worker.get("exit_code") != 0 or worker.get("collection_error")
                            or worker.get("command") != commands[i]):
                        continue
                    result[group, i] = {"row": row, "origin": {"path": str(path), "sha256": ref["sha256"]}}
        except (OSError, ValueError, KeyError, TypeError):
            continue
    return result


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
