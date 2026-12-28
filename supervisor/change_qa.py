"""Conservative, operator-declared behavioral impact and retained proof."""
from pathlib import Path
import hashlib
import json

import governance as gov

VERSION = 1


def initial_policy(plan):
    """Native paths are impact hints. Only reviewed declarations close a boundary."""
    declared = plan.get("qa_dependencies", {})
    rows = {r["id"]: dict(declared.get(r["id"], {})) for r in plan["requirements"]}
    for check in plan.get("native_checks", []):
        for rid in check["requirements"]:
            row = rows[rid]
            if not row.get("complete"):
                paths = [p for p in check["paths"] if not any(x in p for x in "*?[]")]
                row["paths"] = sorted(set(row.get("paths", [])) | set(paths))
            row["depends_on"] = sorted(set(row.get("depends_on", [])) |
                                       (set(check["requirements"]) - {rid}))
    return {"mode": "targeted", "requirements": rows}


def policy(cfg):
    p = cfg.get("change_qa", {})
    if not isinstance(p, dict) or set(p) - {"mode", "requirements", "dependency_manifest", "probe_commands", "max_probes", "command_groups"}:
        raise ValueError("Invalid change_qa policy")
    mode = p.get("mode", "full")
    if mode not in ("full", "targeted"):
        raise ValueError("Invalid change_qa mode")
    limit = p.get("max_probes", 2)
    if type(limit) is not int or not 0 <= limit <= 5:
        raise ValueError("Invalid change_qa probe limit")
    return p


def ordinary_selection(cfg, required, before, after, assigned=(), phase="fast"):
    """Select reviewed ordinary commands; absent or uncertain mappings run in full.

    command_groups is keyed by the exact group-index command name. Each entry
    binds the command digest, requirement IDs and a fast/integration/final tier.
    """
    if phase not in ("fast", "integration", "final"):
        raise ValueError("Invalid QA phase")
    selection = select(cfg, required, (cfg.get("protected_suite") or {}).get("checks", []),
                       before, after, assigned)
    mappings = policy(cfg).get("command_groups", {})
    if not isinstance(mappings, dict):
        raise ValueError("Invalid ordinary command groups")
    result = {}
    for group in ("validation_commands", "test_commands"):
        for index, argv in enumerate(cfg.get(group, [])):
            name = f"{group}-{index}"
            rule = mappings.get(name)
            valid = (isinstance(rule, dict) and set(rule) == {"command_sha256", "requirements", "tier"}
                     and rule["command_sha256"] == gov.digest(argv)
                     and isinstance(rule["requirements"], list) and bool(rule["requirements"])
                     and all(isinstance(r, str) and r in required for r in rule["requirements"])
                     and rule["tier"] in ("fast", "integration", "final"))
            if not valid or selection["fallback"] or phase == "final":
                result[name] = {"run": True, "reason": "full coverage"}
            elif rule["tier"] == "final" or (rule["tier"] == "integration" and phase == "fast"):
                # Deferred checks require the corresponding later phase.
                result[name] = {"run": False, "reason": "later phase"}
            else:
                affected = bool(set(rule["requirements"]) & set(selection["impacted"]))
                result[name] = {"run": affected, "reason": "affected" if affected else "unaffected"}
    return result


def mappings(cfg):
    p = policy(cfg)
    rows = dict(p.get("requirements", {}))
    source = "operator"
    manifest = p.get("dependency_manifest")
    if manifest:
        raw = Path(manifest["path"]).read_bytes()
        if hashlib.sha256(raw).hexdigest() != manifest["sha256"]:
            raise ValueError("Dependency manifest changed")
        extra = json.loads(raw)["requirements"]
        if rows.keys() & extra.keys():
            raise ValueError("Duplicate dependency mapping")
        rows.update(extra)
        source = "operator and pinned dependency manifest"
    for rid, row in rows.items():
        if (not isinstance(rid, str) or not isinstance(row, dict)
                or set(row) - {"paths", "depends_on", "complete", "invariant"}
                or type(row.get("complete", False)) is not bool):
            raise ValueError("Invalid behavior mapping")
        for key in ("paths", "depends_on"):
            values = row.get(key, [])
            if not isinstance(values, list) or any(not isinstance(v, str) or not v for v in values):
                raise ValueError("Invalid behavior dependencies")
        for path in row.get("paths", []):
            if "\\" in path or ":" in path or path.startswith("/") or ".." in path.split("/") or "*" in path:
                raise ValueError("Use relative file or directory paths")
    return rows, source


def derived_mappings(cfg, required, rules):
    """Task scopes suggest impact only. Completeness requires an explicit boundary."""
    rows, _ = mappings(cfg)
    result = {r: dict(row, source="operator" if r in policy(cfg).get("requirements", {}) else "pinned",
                      complete=row.get("complete", False))
              for r, row in rows.items()}
    for row in result.values():
        row["sources"] = [row["source"]]
    data = json.loads(Path(cfg["tasks_file"]).read_text(encoding="utf-8-sig")) if cfg.get("tasks_file") else []
    tasks = data if isinstance(data, list) else data.get("tasks", [])
    task_ids = {t["id"]: t.get("requirement_ids") or
                [t["id"] + ":C" + str(i + 1) for i in range(len(t.get("criteria", [])))]
                for t in tasks}
    for task in tasks:
        ids = set(task_ids[task["id"]]) & required.keys()
        deps = {r for dep in task.get("dependencies", []) for r in task_ids.get(dep, [])}
        for rid in ids:
            row = result.setdefault(rid, {"paths": [], "depends_on": [], "complete": False, "source": "task scope"})
            row["sources"] = sorted(set(row.get("sources", [])) | {"task scope", "task dependencies"})
            if not row["complete"]:
                row["paths"] = sorted(set(row.get("paths", [])) | set(task.get("scope", [])))
            row["depends_on"] = sorted(set(row.get("depends_on", [])) | (deps - {rid}))
    for rule in rules:
        ids = set(rule.get("requirement_ids", [])) & required.keys()
        # A shared protected assertion couples its requirements for impact selection.
        for rid in ids:
            row = result.setdefault(rid, {"paths": [], "depends_on": [], "complete": False, "source": "check relationship"})
            row["sources"] = sorted(set(row.get("sources", [])) | {"protected check"})
            row["depends_on"] = sorted(set(row.get("depends_on", [])) | (ids - {rid}))
    for check in (cfg.get("native_qa") or {}).get("checks", []):
        ids = set(check["requirements"]) & required.keys()
        for rid in ids:
            row = result.setdefault(rid, {"paths": [], "depends_on": [], "complete": False, "source": "native check"})
            if not row["complete"]:
                row["paths"] = sorted(set(row.get("paths", [])) |
                                      {p for p in check["paths"] if not any(x in p for x in "*?[]")})
            state_paths = (check.get("fixture_state") or {}).get("paths", [])
            row["paths"] = sorted(set(row.get("paths", [])) | set(state_paths))
            row["sources"] = sorted(set(row.get("sources", [])) | {"native check"})
            row["depends_on"] = sorted(set(row.get("depends_on", [])) | (ids - {rid}))
    return result


def matches(path, scope):
    return path == scope or scope.endswith("/") and path.startswith(scope)


def dependency_inputs(ids, rows):
    """Return the reviewed transitive requirement and file scope for a check."""
    reached, pending = set(), list(ids)
    while pending:
        rid = pending.pop()
        if rid in reached:
            continue
        reached.add(rid)
        pending.extend(rows.get(rid, {}).get("depends_on", []))
    return reached, {path for rid in reached for path in rows.get(rid, {}).get("paths", [])}


def _changed_paths(before, after):
    return sorted(p for p in before.keys() | after.keys() if before.get(p) != after.get(p))


def _policy_fallback(force, cfg, rows, required):
    fallback = force
    if policy(cfg).get("mode", "full") != "targeted":
        fallback = fallback or "full policy"
    if any(
        r not in rows
        or not rows[r].get("complete")
        or not rows[r].get("paths")
        or any(d not in rows for d in rows[r].get("depends_on", []))
        for r in required
    ):
        fallback = fallback or "incomplete dependency mapping"
    return fallback


def _check_transitive_mapping(row, fallback):
    if not row.get("complete") or not row.get("paths"):
        fallback = fallback or "incomplete transitive dependency mapping"
    return fallback


def _check_changed_paths(before, after, changed, explicit, fallback):
    if any(p not in before or p not in after for p in changed):
        fallback = fallback or "added, deleted or renamed input"
    if any(
        not any(matches(p, s) for row in explicit.values() for s in row.get("paths", [])) for p in changed
    ):
        fallback = fallback or "unmapped changed input"
    return fallback


def _check_configuration(configuration_change, fallback):
    if configuration_change:
        fallback = fallback or "project configuration changed"
    return fallback


def _expand_dependencies(rows, impacted, reasons):
    while True:
        added = {r for r in rows if set(rows[r].get("depends_on", [])) & impacted} - impacted
        if not added:
            break
        for r in added:
            reasons[r] = ["affected dependency"]
        impacted.update(added)


def _apply_fallback(fallback, review_scoped, required, reasons, impacted):
    if fallback and not review_scoped:
        impacted = set(required)
        for r in impacted:
            reasons.setdefault(r, []).append(fallback)
    return impacted


def select(cfg, required, rules, before, after, assigned=(), force=None, *, review=False):
    """A complete mapping is an operator assertion of a closed dependency boundary."""
    explicit, source = mappings(cfg)
    rows = derived_mappings(cfg, required, rules)
    changed = _changed_paths(before, after)
    impacted = set(assigned) & required.keys()
    reasons = {r: ["assigned requirement"] for r in impacted}
    fallback = _policy_fallback(force, cfg, rows, required)
    pending = list(required)
    seen = set()
    while pending:
        rid = pending.pop()
        if rid in seen:
            continue
        seen.add(rid)
        row = rows.get(rid, {})
        fallback = _check_transitive_mapping(row, fallback)
        pending.extend(row.get("depends_on", []))
    fallback = _check_changed_paths(before, after, changed, explicit, fallback)
    configuration_change = any(Path(p).name.lower() in {"pyproject.toml", "setup.cfg", "setup.py", "package.json", "package-lock.json",
                                   "yarn.lock", "pnpm-lock.yaml", "cargo.toml", "cargo.lock", "go.mod", "go.sum",
                                   "requirements.txt", "uv.lock", "tsconfig.json"} for p in changed)
    fallback = _check_configuration(configuration_change, fallback)

    def include_direct_impacts(changed, row, impacted, rid, reasons):
        if any(matches(p, s) for p in changed for s in row.get("paths", [])):
            impacted.add(rid)
            reasons.setdefault(rid, []).append("changed dependency")
        if rid in required and (row.get("invariant") or required[rid].get("invariant")):
            impacted.add(rid)
            reasons.setdefault(rid, []).append("required invariant")

    for rid, row in rows.items():
        include_direct_impacts(changed, row, impacted, rid, reasons)
    _expand_dependencies(rows, impacted, reasons)
    impacted &= required.keys()
    # Scope hints can focus read-only review without authorizing proof reuse.
    # Unknown changes, missing scopes and broad input changes still expand it.
    review_scoped = (review and not force and not configuration_change and policy(cfg).get("mode") == "targeted"
                     and all(rows.get(r, {}).get("paths") for r in required)
                     and all(dep in rows and rows[dep].get("paths") for r in seen
                             for dep in rows.get(r, {}).get("depends_on", []))
                     and all(p in before and p in after and any(matches(p, s)
                         for row in rows.values() for s in row.get("paths", [])) for p in changed)
                     and fallback in (None, "incomplete dependency mapping", "incomplete transitive dependency mapping"))
    impacted = _apply_fallback(fallback, review_scoped, required, reasons, impacted)
    checks = []

    def select_rule():
        ids = set(rule.get("requirement_ids") or required) & required.keys()
        why = sorted({reason for r in ids & impacted for reason in reasons.get(r, [])})
        if not rule.get("requirement_ids"):
            why.append("shared protected check")
        dependencies, scopes = dependency_inputs(ids, rows)
        checks.append(
            {
                "index": i,
                "requirements": sorted(ids),
                "reasons": why,
                "dependency_requirements": sorted(dependencies),
                "changed_inputs": [p for p in changed if any(matches(p, s) for s in scopes)],
                "selected": bool(why or (fallback and not review_scoped)),
            }
        )

    for i, rule in enumerate(rules):
        select_rule()
    return {"version": VERSION, "changed_paths": changed, "impacted": sorted(impacted),
            "reasons": reasons, "checks": checks, "fallback": fallback, "review_scoped": review_scoped,
            "mapping_source": source,
            "mappings": {r: {"source": row.get("source"), "sources": row.get("sources", []),
                             "complete": row.get("complete", False)}
                         for r, row in rows.items()}}


def task_dependents(cfg, task, required):
    """Scheduling dependencies conservatively expand delivered behavior scope."""
    if not cfg.get("tasks_file"):
        return set()
    data = json.loads(Path(cfg["tasks_file"]).read_text(encoding="utf-8-sig"))
    tasks = data if isinstance(data, list) else data.get("tasks", [])
    reached = {task["id"]}
    while True:
        added = {t["id"] for t in tasks if set(t.get("dependencies", [])) & reached} - reached
        if not added:
            break
        reached.update(added)
    return {rid for t in tasks if t["id"] in reached - {task["id"]}
            for rid in (t.get("requirement_ids") or
                        [t["id"] + ":C" + str(i + 1) for i in range(len(t["criteria"]))])
            if rid in required}


def boundary(cfg, rule, required, files, gate, rows=None):
    if rows is None:
        rows = derived_mappings(cfg, required, (cfg.get("protected_suite") or {}).get("checks", [rule]))
    ids = set(rule.get("requirement_ids") or required) & required.keys()
    pending = list(ids)
    while pending:
        r = pending.pop()
        row = rows.get(r, {})
        if not row.get("complete") or not row.get("paths"):
            return None
        for dep in row.get("depends_on", []):
            if dep not in rows:
                return None
            if dep not in ids:
                ids.add(dep)
                pending.append(dep)
    scopes = sorted({s for r in ids for s in rows[r]["paths"]})
    inventory = {p: h for p, h in files.items() if any(matches(p, s) for s in scopes)}
    if any(not any(matches(p, s) for p in inventory) for s in scopes):
        return None
    return gov.digest({"rule": rule, "definitions": {r: required.get(r) for r in sorted(ids)},
                       "mapping": {r: rows[r] for r in sorted(ids)}, "files": inventory, "gate": gate,
                       "policy": policy(cfg)})


def previous(a, root, state):
    """Only accepted, hash-bound reports can supply original worker proof."""
    for decision in reversed(state.get("decisions", [])):
        if decision.get("outcome") != "accepted":
            continue
        ref = decision.get("validation", {}).get("change_qa")
        if not ref:
            return {}
        path = Path(ref["path"]).resolve()
        if path != (Path(root) / "runs" / decision["cycle_id"] / "evidence/change-qa.json").resolve():
            return {}
        if not path.is_file() or a.sha_file(path) != ref["sha256"]:
            return {}
        report = a.load_json(path)
        if report.get("candidate") != decision.get("checkpoint"):
            return {}
        return report.get("proofs", {})
    return {}


def _expected_tests(rule, worker):
    expected = rule.get("expected_tests") if rule else None
    recorded_tests = worker.get("expected_tests") or []
    return expected, recorded_tests


def _expand_command(rule, cfg):
    return (
        [v.replace("{suite}", cfg["protected_suite"]["root"]) for v in rule["argv"]] if rule and cfg else None
    )


def _wrong_verification_purpose(cfg, worker):
    return (
        cfg
        and cfg.get("approved_plan")
        and (worker.get("attempt") or {}).get("purpose", "verification") != "verification"
    )


def valid_origin(a, root, proof, rule=None, cfg=None, cache=None):
    def find_origin():
        return next(r for r in document["results"] if r.get("check_index") == proof["index"])

    def matches_candidate(row):
        return (
            all(document.get(k) == proof["candidate"].get(k) for k in ("source_id", "tree_id"))
            and not row.get("exit_code")
            and not row.get("worker_error")
            and not row.get("collection_error")
            and (not rule or proof.get("check") == gov.digest(rule))
            and proof.get("worker_record") == row.get("worker_record")
            and proof.get("worker_sha256") == row.get("worker_record_sha256")
        )

    try:
        import codex_access
        path = Path(proof["summary"]).resolve()
        if path.parent.parent.parent != (Path(root) / "runs").resolve():
            return False
        key = (str(path), proof["sha256"])
        if cache is not None and key in cache:
            document, _ = cache[key]
        else:
            if a.sha_file(path) != proof["sha256"]:
                return False
            files = codex_access.project_check_evidence(path, path.parent.parent)
            document = a.load_json(path)
            if cache is not None:
                cache[key] = (document, files)
        row = find_origin()
        worker = a.load_json(Path(row["worker_record"]))
        expected, recorded_tests = _expected_tests(rule, worker)
        command = _expand_command(rule, cfg)
        if _wrong_verification_purpose(cfg, worker):
            return False
        return (matches_candidate(row)
                and (not command or row.get("project_command") == command)
                and not worker.get("collection_error") and not worker.get("failed_test_identities")
                and (not expected or (recorded_tests == expected
                     and type(worker.get("test_count")) is int and worker["test_count"] >= rule["minimum"]))
                and (not recorded_tests or (
                    sorted(worker.get("executed_test_identities") or []) == sorted(recorded_tests)
                    and all(worker.get("calls_by_test", {}).get(t, 0) > 0
                            and worker["calls_by_test"][t] == sum(
                                c.get("test_identity") == t for c in row.get("candidate_calls", []))
                            for t in recorded_tests)))
                and worker.get("candidate") == proof["candidate"] and worker.get("worker_released") is True
                and worker.get("exit_code") == 0)
    except (OSError, ValueError, KeyError, StopIteration, TypeError):
        return False


def prepare(a, cfg, root, state, required, rules, base, target, ids, gate, force=None):
    report = select(cfg, required, rules, base["files"], target["files"], ids, force)
    if not report["fallback"]:
        import project_runner
        project_runner.runtime(cfg)
        suite = cfg["protected_suite"]
        project_runner.verify_inventory(suite["root"], suite["manifest"], suite["sha256"])
        for item in (cfg.get("project_qa") or {}).get("read_roots", []):
            project_runner.verify_inventory(item["path"], item["manifest"], item["sha256"])
        if cfg.get("check_artifacts"):
            report["fallback"] = "artifact inputs require full verification"
            for item in report["checks"]:
                item["selected"] = True
                item["reasons"].append(report["fallback"])
    old = previous(a, root, state) if not report["fallback"] else {}
    proofs = {}
    rows = derived_mappings(cfg, required, (cfg.get("protected_suite") or {}).get("checks", rules))
    evidence_cache = {}
    for item, rule in zip(report["checks"], rules):
        key = gov.digest(rule)
        bound = boundary(cfg, rule, required, target["files"], gate, rows)
        item["boundary"] = bound
        proof = old.get(key)
        if not item["selected"] and bound and proof and proof.get("boundary") == bound and valid_origin(a, root, proof, rule, cfg, evidence_cache):
            item.update(status="carried_forward", prior_status="verified",
                        reasons=["unchanged verified dependency boundary"])
            proofs[key] = proof
        else:
            item.update(selected=True, status="invalidated" if proof else "pending")
            item["prior_status"] = item["status"]
            if not item["reasons"]:
                item["reasons"] = ["no valid matching proof or dependency boundary"]
    report.update(candidate=a.identity(target), gate=gate, proofs=proofs)
    return report


def finish(a, report, rules, summary, root=None, cfg=None):
    rows = a.load_json(Path(summary))["results"]
    by_index = {r["check_index"]: r for r in rows}
    evidence_cache = {}
    for item, rule in zip(report["checks"], rules):
        if not item["selected"]:
            continue
        row = by_index.get(item["index"])
        proof = {"boundary": item["boundary"], "candidate": report["candidate"], "check": gov.digest(rule),
                 "summary": str(summary), "sha256": a.sha_file(Path(summary)), "index": item["index"]}
        if row:
            proof.update(worker_record=row.get("worker_record"), worker_sha256=row.get("worker_record_sha256"))
        if (row and row.get("exit_code") == 0 and row.get("worker_record")
                and not row.get("worker_error") and not row.get("collection_error")
                and (root is None or valid_origin(a, root, proof, rule, cfg, evidence_cache))):
            item["status"] = "executed"
            if item["boundary"]:
                report["proofs"][gov.digest(rule)] = proof
        else:
            item["status"] = "invalidated"
    return report


def _validate_probe_scope(rid, allowed, command, probe):
    if (
        rid not in allowed
        or command.get("requirement_id") != rid
        or not isinstance(probe["reason"], str)
        or len(probe["reason"].strip()) < 12
        or probe["field"] not in ("output", "exit_code")
        or probe["operator"] not in ("equal", "contains", "not_equal")
        or not isinstance(probe["expected"], str)
        or len(probe["expected"]) > 4096
    ):
        raise ValueError("Unapproved behavioral probe")


def probe_rules(cfg, proposals, allowed):
    """Compile bounded data to the same restricted assertion grammar as approved checks."""
    import protected_assertions
    p = policy(cfg)
    if not isinstance(proposals, list) or len(proposals) > p.get("max_probes", 2):
        raise ValueError("Too many behavioral probes")
    result = []
    for i, probe in enumerate(proposals):
        if set(probe) != {"requirement_id", "command_id", "field", "operator", "expected", "reason"}:
            raise ValueError("Invalid probe fields")
        rid = probe["requirement_id"]
        command = p.get("probe_commands", {}).get(probe["command_id"], {})
        _validate_probe_scope(rid, allowed, command, probe)
        argv = command.get("argv")
        if not isinstance(argv, list) or not argv or any(not isinstance(x, str) for x in argv):
            raise ValueError("Invalid probe command")
        expected = int(probe["expected"]) if probe["field"] == "exit_code" else probe["expected"]
        if probe["operator"] == "contains" and not isinstance(expected, str):
            raise ValueError("Contains requires output")
        method = {"equal": "assertEqual", "contains": "assertIn", "not_equal": "assertNotEqual"}[probe["operator"]]
        args = (repr(expected) + ", r.output") if method == "assertIn" else ("r." + probe["field"] + ", " + repr(expected))
        name = "test_probe_" + str(i)
        source = ("import unittest\nfrom supervisor_blackbox import check\n"
                  "class Diagnostic(unittest.TestCase):\n    def " + name + "(self):\n"
                  "        r = check(" + repr(argv) + ")\n        self." + method + "(" + args + ")\n")
        control = command.get("negative_control_argv")
        if control is not None:
            if not isinstance(control, list) or not control or any(not isinstance(x, str) for x in control):
                raise ValueError("Invalid negative control command")
            inverse = {"assertEqual": "assertNotEqual", "assertNotEqual": "assertEqual", "assertIn": "assertNotIn"}[method]
            control_args = (repr(expected) + ", control.output") if method == "assertIn" else (
                "control." + probe["field"] + ", " + repr(expected))
            source += "        control = check(" + repr(control) + ")\n        self." + inverse + "(" + control_args + ")\n"
        protected_assertions.parse(source, "Diagnostic", name)
        identity = "diagnostic_probe.py::Diagnostic::" + name
        result.append({"source": source, "identity": identity, "requirement": rid})
    return result


def expand(required, proposals):
    if not isinstance(proposals, list) or len(proposals) > 20:
        raise ValueError("Invalid impact expansion")
    result = {}
    for item in proposals:
        if (set(item) != {"id", "reason"} or item["id"] not in required or item["id"] in result
                or not isinstance(item["reason"], str) or len(item["reason"].strip()) < 12):
            raise ValueError("Invalid impact expansion")
        result[item["id"]] = item["reason"]
    return result


def expansion_checks(cfg, required, checks, requested):
    rows = derived_mappings(cfg, required, checks)
    ids = set(requested)
    ids.update(r for r, entry in required.items() if entry.get("invariant") or rows.get(r, {}).get("invariant"))
    pending = list(ids)
    while pending:
        for dep in rows.get(pending.pop(), {}).get("depends_on", []):
            if dep not in ids:
                ids.add(dep)
                pending.append(dep)
    return {i for i, check in enumerate(checks)
            if not check.get("requirement_ids") or set(check["requirement_ids"]) & ids}


def replay_binding(a, cfg, root, summary, digest, index, candidate):
    """Reconstruct a defect probe from its original trusted worker plan."""
    import codex_access
    import project_runner
    path = Path(summary).resolve()
    if (not path.is_relative_to((Path(root) / "runs").resolve()) or a.sha_file(path) != digest
            or path.name != "protected_commands.json"):
        raise ValueError("Diagnostic summary changed")
    codex_access.project_check_evidence(path, path.parent.parent)
    plan = a.load_json(path.parent / "project-qa-plan.json")
    if (plan["candidate"] != candidate or plan["configuration_sha256"] != project_runner.check_configuration(cfg)
            or not plan.get("diagnostic_probes")):
        raise ValueError("Diagnostic contract or candidate changed")
    proposals = plan["diagnostic_probes"]
    compiled = probe_rules(cfg, proposals, set(plan["protected_requirement_ids"]))
    if type(index) is not int or not 0 <= index < len(compiled):
        raise ValueError("Invalid diagnostic index")
    probe = proposals[index]
    command = policy(cfg)["probe_commands"][probe["command_id"]]
    if command.get("assertion") != {k: probe[k] for k in ("field", "operator", "expected")}:
        raise ValueError("Diagnostic assertion is not operator approved")
    rows = [r for r in a.load_json(path)["results"] if r.get("check_index") is not None
            and r["check_index"] >= 0]
    identity = compiled[index]["identity"]
    matching = []
    for row in rows:
        if not row.get("worker_record"):
            continue
        worker = a.load_json(Path(row["worker_record"]))
        if worker.get("expected_tests") == [identity]:
            matching.append((row, worker))
    if len(matching) != 1:
        raise ValueError("Diagnostic worker missing or ambiguous")
    row, worker = matching[0]
    calls = row.get("candidate_calls", [])

    def invalid_replay_result(row, worker, identity, calls, probe):
        return (
            not row.get("exit_code")
            or row.get("worker_error")
            or row.get("collection_error")
            or worker.get("worker_released") is not True
            or worker.get("candidate") != candidate
            or worker.get("failed_test_identities") != [identity]
            or len(calls) != 1
            or calls[0].get("test_identity") != identity
            or (probe["field"] == "output" and calls[0].get("exit_code") != 0)
        )

    if (invalid_replay_result(row, worker, identity, calls, probe)):
        raise ValueError("Diagnostic did not establish a behavioral failure")
    return {"summary": str(path), "sha256": digest, "index": index, "candidate": candidate,
            "identity": identity, "requirement": probe["requirement_id"],
            "compiled_sha256": gov.digest(compiled[index]), "worker_sha256": row.get("worker_record_sha256"),
            "plan_sha256": a.sha_file(path.parent / "project-qa-plan.json"),
            "proposals": proposals}


def verify_replay(a, cfg, root, binding):
    rebuilt = replay_binding(a, cfg, root, binding["summary"], binding["sha256"],
                             binding["index"], binding["candidate"])
    if rebuilt != binding:
        raise ValueError("Diagnostic replay binding changed")
    return rebuilt
