"""Checkpoint-bound independent oversight. Only the coordinator writes scheduling state."""
from pathlib import Path, PurePosixPath
import fnmatch
import json
import re
import threading
import time
import uuid

import governance as gov
import qa_coverage

SEVERITIES = ("critical", "high", "medium", "low", "informational")
RISK_PATTERNS = (
    "auth", "permission", "credential", "secret", "crypto", "payment", "billing",
    "migration", "security", "sandbox", "isolation", "protected", "governance",
    "architecture", "destructive", "verification", "codex_access", "isolated_worker",
    "project_runner",
)
DEFAULTS = {"sprints": 5, "active_seconds": 1800, "milestones": True,
            "high_risk_patterns": [], "milestone_tasks": [], "max_attempts": 2,
            "phase_seconds": 600, "max_findings": 8, "max_open_repairs": 4,
            "high_risk_file_count": 20}
_jobs = {}


def owned_cycle(root):
    job = _jobs.get(Path(root).resolve())
    return job["cycle"] if job and job["thread"].is_alive() else None


def policy(cfg):
    options = cfg.get("independent_qa", {})
    if not isinstance(options, dict) or set(options) - (set(DEFAULTS) | {"mode"}):
        raise ValueError("Invalid independent_qa configuration")
    p = dict(DEFAULTS, **options)
    p.setdefault("mode", "asynchronous" if cfg.get("mode") == "project" else "synchronous")
    if p["mode"] not in ("synchronous", "asynchronous", "disabled"):
        raise ValueError("Invalid independent QA policy")
    if p["mode"] == "disabled" and cfg.get("mode") != "fixture":
        raise ValueError("Disabled QA is restricted to fixture testing and benchmarking")
    if cfg.get("native_qa") and p["mode"] != "asynchronous":
        raise ValueError("Native QA requires asynchronous independent QA")
    if p["mode"] != "synchronous" and cfg.get("workflow", "routed" if cfg.get("mode") == "project" else "legacy") != "routed":
        raise ValueError("Asynchronous or disabled QA requires the routed workflow")
    for key, ceiling in (("sprints", 10000), ("active_seconds", 86400),
                         ("max_attempts", 3), ("phase_seconds", 600),
                         ("max_findings", 20), ("max_open_repairs", 20), ("high_risk_file_count", 10000)):
        if type(p[key]) is not int or not 1 <= p[key] <= ceiling:
            raise ValueError("Invalid independent QA limit: " + key)
    if type(p["milestones"]) is not bool or any(
        not isinstance(p[k], list) or any(not isinstance(v, str) or not v for v in p[k])
        for k in ("high_risk_patterns", "milestone_tasks")
    ):
        raise ValueError("Invalid independent QA triggers")
    return p


def high_risk(cfg, paths):
    """Operator-controlled classification of actual changed paths."""
    p = policy(cfg)
    paths = list(paths)
    if len(set(paths)) >= p["high_risk_file_count"]:
        return True
    patterns = p["high_risk_patterns"]
    for path in paths:
        normalized = path.replace("\\", "/").lower()
        if any(word in normalized for word in RISK_PATTERNS) or any(
            fnmatch.fnmatchcase(normalized, pattern.lower()) for pattern in patterns
        ):
            return True
    return False


def separated(cfg):
    """Whether the operator approved independent functional acceptance policy."""
    binding = cfg.get("approved_plan") or {}
    if not binding:
        return False
    import hashlib
    raw = Path(binding["path"]).read_bytes()
    if hashlib.sha256(raw).hexdigest() != binding.get("sha256"):
        raise ValueError("Approved plan changed")
    return json.loads(raw.decode("utf-8-sig")).get("qa_policy") == "functional-v1"


def functional_ready(ledger, cfg):
    """Require implementation evidence before testing, without requiring QA first."""
    import routed
    gate = routed.gate_identity(cfg)
    for rid, definition in ledger.get("active", {}).items():
        record = ledger.get("implemented", {}).get(rid) or ledger.get("verification", {}).get(rid, {})
        if (record.get("definition") != gov.digest(definition) or not record.get("evidence_sha256")):
            raise ValueError("Missing current implementation evidence: " + rid)
        if record.get("gate_sha256") != gate:
            import approved_plan
            if (not cfg.get("state_dir") or not approved_plan.compatible_implementation_gate(
                    cfg, record.get("gate_sha256"), gate)):
                raise ValueError("Missing current implementation evidence: " + rid)


def requires_criterion_review(cfg, task):
    """Deferred plans need independent criterion judgments before promotion."""
    if separated(cfg):
        return False
    binding = cfg.get("approved_plan") or {}
    if not binding:
        return False
    plan = json.loads(Path(binding["path"]).read_text(encoding="utf-8-sig"))
    return plan.get("adoption", {}).get("version") == 3


def reserve_review(cfg, task):
    if separated(cfg):
        return False
    mode = policy(cfg)["mode"]
    return (requires_criterion_review(cfg, task) or mode == "synchronous" or mode == "asynchronous" and
            (bool(task.get("qa_finding_id")) or any(p == "." or p.endswith("/") for p in task["scope"])
             or high_risk(cfg, task["scope"])))


def review_gate(cfg):
    import routed
    from pathlib import Path
    template = Path(__file__).parent / "templates/oversight_qa.txt"
    schema = Path(__file__).parent / "schemas/oversight_qa.json"
    import hashlib
    root = Path(__file__).parent
    reviewers = {name: hashlib.sha256((root / name).read_bytes()).hexdigest()
                 for name in ("agency.py", "qa_coverage.py", "qa_oversight.py")}
    return gov.digest([4, qa_coverage.VERSION, qa_coverage.BATCH_SIZE, routed.gate_identity(cfg), policy(cfg),
                       reviewers, template.read_text(encoding="utf-8-sig"), schema.read_text(encoding="utf-8-sig")])


def completion_binding(cfg, ledger, checkpoint):
    """Bind a completion review to the operator inputs and the delivered floor."""
    import hashlib
    inputs = {key: hashlib.sha256(Path(cfg[key]).read_bytes()).hexdigest()
              for key in ("tasks_file", "requirements_file") if cfg.get(key)}
    inputs["release_evidence"] = cfg.get("release_evidence")
    return gov.digest({"checkpoint": checkpoint, "inputs": inputs,
                       "definitions": ledger.get("active", {}),
                       "lifecycle": ledger.get("lifecycle", {}),
                       "plan": (cfg.get("approved_plan") or {}).get("sha256"),
                       "gate": review_gate(cfg)})

def initialize(state, current):
    if "independent_qa" not in state:
        state["independent_qa"] = {
            "version": 1, "baseline": {k: current[k] for k in ("source_id", "tree_id", "candidate_id")},
            "baseline_files": current["files"], "checkpoints": [], "reviews": [], "findings": {},
            "active": None, "last": None, "active_seconds": 0, "reviewed_seconds": 0,
            "request_seen": None, "attempts": {}, "interrupted": [],
        }
    q = state["independent_qa"]
    if q.get("version") != 1:
        raise ValueError("Unsupported independent QA state")
    return q


def accepted(state, checkpoint, files, task, seconds):
    q = state["independent_qa"]
    q["checkpoints"].append({"checkpoint": checkpoint, "task": task["id"],
                             "requirements": task.get("requirement_ids") or [
                                 task["id"] + ":C" + str(i + 1) for i in range(len(task["criteria"]))],
                             "milestone": bool(task.get("milestone")), "seconds": max(0, seconds)})
    q["active_seconds"] += max(0, seconds)


def record_inline(root, state, cycle):
    """Account for mandatory high-risk reviews alongside background audit usage."""
    q = state["independent_qa"]
    events = [e for e in gov.attempt_events(root, cycle)
              if e.get("phase", "").startswith("routed_qa")]
    if not events:
        return
    from datetime import datetime
    starts = {}
    seconds = 0
    usage = []
    for e in events:
        if e["event"] == "phase_started":
            starts[e["phase"]] = datetime.fromisoformat(e["at"]).timestamp()
        elif e["event"] == "phase_finished":
            seconds += max(0, datetime.fromisoformat(e["at"]).timestamp() - starts.get(e["phase"], 0))
            if e.get("usage"):
                usage.append(e["usage"])
    q.setdefault("inline_reviews", []).append({"cycle": cycle, "seconds": seconds,
        "model_calls": len(starts), "usage": {
            k: sum(u[k] for u in usage if k in u) if any(k in u for u in usage) else None
            for k in ("input_tokens", "cached_input_tokens", "output_tokens")}})


def triggers(cfg, q, current, *, complete=False, request=None, gate=None):
    p = policy(cfg)
    if p["mode"] != "asynchronous" or q["active"]:
        return []
    if separated(cfg):
        last = q["last"]
        if complete:
            retry = bool(request and request != q["request_seen"])
            return ["final"] if retry or not (last and last["checkpoint"] == current
                                       and last.get("final") and last.get("gate") == gate) else []
        # Only explicitly approved, coherent checkpoint milestones may run.
        binding = cfg.get("approved_plan") or {}
        plan = json.loads(Path(binding["path"]).read_text(encoding="utf-8-sig"))
        milestone = next((c for c in reversed(q["checkpoints"])
                          if c["checkpoint"] == current and c["task"] in plan.get("qa_milestones", {})), None)
        if not milestone or (last and last["checkpoint"] == current and
                             not (request and request != q["request_seen"])):
            return []
        return ["milestone"]
    last = q["last"]
    start = last["checkpoint_count"] if last else 0
    pending = q["checkpoints"][start:]
    same = bool(last and last["checkpoint"] == current and last.get("final")
                and (gate is None or last.get("gate") == gate))
    reasons = []
    if pending and len(pending) >= p["sprints"]:
        reasons.append("sprints")
    if pending and q["active_seconds"] - q["reviewed_seconds"] >= p["active_seconds"]:
        reasons.append("active_time")
    if p["milestones"] and any(c["milestone"] or c["task"] in p["milestone_tasks"] for c in pending):
        reasons.append("milestone")
    if request and request != q["request_seen"]:
        reasons.append("manual")
    if q.get("needs_recheck"):
        reasons.append("recheck")
    if complete and not same:
        reasons.append("final")
    return reasons


def applicable_finding(finding, files, definitions):
    return (all(files.get(path) == digest for path, digest in finding["file_hashes"].items())
            and all(rid in definitions and gov.digest(definitions[rid]) == digest
                    for rid, digest in finding["requirement_hashes"].items()))


def blocked_paths(q, paths, files, definitions):
    for finding in q.get("findings", {}).values():
        if (finding["severity"] == "critical" and finding["status"] == "verified"
                and applicable_finding(finding, files, definitions)
                and any(p == f or p.endswith("/") and f.startswith(p)
                        for p in paths for f in finding["file_hashes"])):
            return True
    return False


def finding_record(raw, checkpoint, files, definitions):
    paths = sorted(set(raw["files"]))
    ids = sorted(set(raw["requirement_ids"]))
    if (raw["severity"] not in SEVERITIES or not paths or not ids
            or any(p not in files or files[p] is None for p in paths)
            or any(rid not in definitions for rid in ids)
            or not raw["summary"].strip() or not raw["evidence"].strip()
            or not raw["remediation"].strip() or not raw["acceptance"].strip()):
        raise ValueError("Finding lacks approved requirements or checkpoint evidence")
    key = gov.digest([ids, paths, raw["reproduction"].strip() or
                      " ".join(raw["summary"].lower().split())])[:20]
    return {"id": "QA-" + key, "checkpoint": checkpoint, "severity": raw["severity"],
            "requirement_ids": ids, "file_hashes": {p: files[p] for p in paths},
            "requirement_hashes": {r: gov.digest(definitions[r]) for r in ids},
            "summary": raw["summary"], "evidence": raw["evidence"], "reproduction": raw["reproduction"],
            "remediation": raw["remediation"], "acceptance": raw["acceptance"], "status": "pending"}


def refresh_findings(q, files, definitions):
    for f in q["findings"].values():
        if f.get("assignment") in q.get("resolved_assignments", set()):
            f["status"] = "resolved"
            continue
        if f["status"] in ("pending", "verified", "recorded", "maintenance") and not applicable_finding(f, files, definitions):
            f["status"] = "superseded"


def recover(root, state):
    """A previous process cannot be assumed to have completed its audit."""
    q = state.get("independent_qa")
    if q and q.get("active") and Path(root).resolve() not in _jobs:
        active = q["active"]
        cycle = Path(active["directory"]).resolve()
        if cycle.parent != (Path(root) / "runs").resolve():
            raise ValueError("Invalid audit directory")
        if (cycle / "evidence/oversight-result.json").is_file():
            return
        contract = json.loads((cycle / "task-contract.json").read_text(encoding="utf-8"))
        if gov.attempt_state(root, cycle.name) in ("assigned", "executing", "validating"):
            gov.finish(root, {"contract": contract}, "interrupted", "Audit process ended")
        q["interrupted"].append(dict(active, status="interrupted"))
        q["active"] = None


def request_path(root):
    return Path(root) / "qa-request.json"


def request(root):
    gov.atomic(request_path(root), {"id": uuid.uuid4().hex, "at": gov.utc()})


def requested(root):
    path = request_path(root)
    return json.loads(path.read_text(encoding="utf-8")).get("id") if path.exists() else None


def _diagnostic_followup(a, cfg, active, root, cycle, envelope, stage, stop, index,
                         index_hash, *, native=False):
    """Review immutable diagnostic evidence once without accepting further proposals."""
    envelope["prior"].update(context_sha256=index_hash, inspect_diagnostics=True)
    result = a.invoke(cfg, {"active": active}, root, cycle, "oversight_qa", envelope, stage, stop,
                      track_phase=False, invocation_label=("oversight_qa.native_diagnostics"
                      if native else "oversight_qa.diagnostics"))
    if (result.get("probes") or result.get("expansions") or result.get("native_requests")
            or result.get("guest_requests") or result["context_sha256"] != index_hash
            or a.sha_file(index) != index_hash):
        raise ValueError(("Native diagnostic" if native else "Diagnostic") + " follow-up exceeded its review budget")
    return result


def _worker(a, cfg, root, cycle, active, current, context, stop, available_definitions):
    """Write only audit artifacts. Never mutate coordinator state or canonical source."""
    started = time.time()
    if separated(cfg) and set(active["reasons"]) & {"final", "milestone"}:
        return _functional_worker(a, cfg, root, cycle, active, current, context, stop, available_definitions)
    try:
        stage = cycle / "stage"
        stage_cfg = a.stage_config(cfg, stage, current)
        a.check_unchanged(stage_cfg, current)
        # Several requirements and accepted reports can cite the same original
        # protected command summary. Verify each source once per audit.
        proof_cache = {}
        for attempt in context["engineering_attempts"]:
            observed = {}
            for name, record in attempt["validation"].items():
                if not isinstance(record, dict):
                    continue
                path = record.get("path") or record.get("evidence_path")
                digest = record.get("sha256")
                if not path or not digest:
                    continue
                source = Path(path).resolve()
                if not source.is_relative_to((root / "runs").resolve()):
                    raise ValueError("Engineering verification evidence changed")
                data = qa_coverage.verified_receipt(source, digest)
                if name == "change_qa":
                    import change_qa
                    import routed
                    suite_checks = (cfg.get("protected_suite") or {}).get("checks", [])
                    read_paths = [str(source)]
                    historical = []
                    if data.get("candidate") != attempt["checkpoint"]:
                        raise ValueError("Engineering QA report belongs to another candidate")
                    same_gate = data.get("gate") == routed.gate_identity(cfg)
                    current_report = same_gate and data.get("candidate") == a.identity(current)
                    for key, proof in data.get("proofs", {}).items():
                        rule = next((c for c in suite_checks if gov.digest(c) == key), None) if same_gate else None
                        # Old contracts may no longer be available. Verify their bound original
                        # evidence without treating them as proof for the current contract.
                        if (proof.get("check") != key or (current_report and rule is None)
                                or not change_qa.valid_origin(a, root, proof, rule, cfg, proof_cache)):
                            raise ValueError("Retained QA proof changed")
                        if rule is None or data.get("candidate") != a.identity(current) or proof["candidate"] != a.identity(current):
                            historical.append({"check": key, "candidate": proof["candidate"],
                                               "gate": data.get("gate"), "summary": proof["summary"],
                                               "sha256": proof["sha256"], "index": proof["index"]})
                        original = Path(proof["summary"]).resolve()
                        _, files = proof_cache[(str(original), proof["sha256"])]
                        read_paths.extend([str(original), *map(str, files)])
                    observed[name] = {"path": str(source), "sha256": digest, "read_paths": list(dict.fromkeys(read_paths)),
                                      "checks": data.get("checks", []), "historical_proofs": historical}
                    continue
                observed[name] = {"sha256": digest, "path": str(source), "results": [
                    {k: row.get(k) for k in ("exit_code", "test_count", "worker_error", "collection_error")}
                    for row in data.get("results", [])]}
                if cfg.get("mode") == "project" and name in ("protected_commands", "test_commands", "validation_commands"):
                    import codex_access
                    if (data.get("source_id") != attempt["checkpoint"]["source_id"]
                            or data.get("tree_id") != attempt["checkpoint"]["tree_id"]):
                        raise ValueError("Verification candidate differs from audit checkpoint")
                    files = codex_access.project_check_evidence(source, source.parent.parent)
                    observed[name]["read_paths"] = [str(source), *map(str, files)]
                    for row, detail in zip(data.get("results", []), observed[name]["results"]):
                        detail["command"] = row.get("project_command")
                        if row.get("worker_record"):
                            worker = json.loads(Path(row["worker_record"]).read_text(encoding="utf-8"))
                            detail["expected_tests"] = worker.get("expected_tests")
                            detail["executed_test_identities"] = worker.get("executed_test_identities")
                            detail["candidate"] = worker.get("candidate")
                            detail["assertion_observations"] = worker.get("assertion_observations")
                    if name == "protected_commands":
                        suite = cfg["protected_suite"]
                        observed[name]["assertions"] = {
                            rid: [str(Path(suite["root"]) / test.split("::")[0])
                                  for test in rule.get("expected_tests", [])]
                            for rule in suite["checks"] for rid in rule.get("requirement_ids", [])}

            attempt["observed_checks"] = observed
        if cfg.get("native_qa"):
            from native_qa.integration import run_review, diagnostic_catalog
            context["native_catalog"] = diagnostic_catalog(cfg["native_qa"], context["definitions"], root)
            if "final" in active["reasons"]:
                context["native_qa"] = context["coverage"].get("native_qa", [])
                context["native_guest_qa"] = context["coverage"].get("native_guest_qa", [])
            else:
                context["native_qa"] = run_review(cfg, root, a.identity(current),
                    context.get("changes"), stop, final=False,
                    impact=context.get("impact"), source=stage, files=current["files"], definitions=context["applicable_definitions"])
        index = cycle / "evidence" / "oversight-context.json"
        gov.atomic(index, context)
        index_hash = a.sha_file(index)
        envelope = {"phase": "oversight_qa", "cycle_id": cycle.name, "stage_root": str(stage),
                    "identity": a.identity(current), "task": {"id": active["task_id"]},
                    "prior": {"citation_index": str(index), "context_sha256": index_hash},
                    "project": {"objective": cfg.get("objective", ""), "references": [
                        str(path) for value in cfg.get("codex_read_roots", [])
                        if (path := Path(value)).is_file() and path.suffix.lower() in (".md", ".json", ".txt")]}}
        if "final" in active["reasons"]:
            ids = sorted(context["coverage"]["requirements"])
            batches = [ids[i:i + qa_coverage.BATCH_SIZE] for i in range(0, len(ids), qa_coverage.BATCH_SIZE)]
            results = []
            if active.get("resume"):
                prior = active["resume"]
                path = Path(prior["path"]).resolve()
                if (not path.is_relative_to((root / "runs").resolve()) or a.sha_file(path) != prior["sha256"]):
                    raise ValueError("Partial review changed")
                previous = json.loads(path.read_text(encoding="utf-8"))
                if previous.get("status") == "partial" and previous.get("context_sha256") == index_hash:
                    results = previous["batches"]
            for number in range(len(results), min(len(batches), len(results) + 30)):
                batch_envelope = dict(envelope, prior=dict(envelope["prior"], criterion_ids=batches[number]))
                assessment = a.invoke(cfg, {"active": active}, root, cycle, "oversight_qa",
                    batch_envelope, stage, stop, track_phase=False, invocation_label="oversight_qa.batch" + str(number))
                if assessment["context_sha256"] != index_hash:
                    raise ValueError("Batch context changed")
                qa_coverage.normalize_review(assessment["criteria"], context["coverage"])
                corrections = qa_coverage.citation_corrections(assessment["criteria"], context["coverage"], batches[number])
                if assessment["status"] == "pass" and corrections:
                    # One fresh judgment of the same immutable batch. The index
                    # supplies available references, and the reviewer must
                    # independently select them and retain its actual verdict.
                    correction_envelope = dict(batch_envelope, prior=dict(batch_envelope["prior"],
                        citation_correction=corrections))
                    assessment = a.invoke(cfg, {"active": active}, root, cycle, "oversight_qa",
                        correction_envelope, stage, stop, track_phase=False,
                        invocation_label="oversight_qa.citations" + str(number))
                    if assessment["context_sha256"] != index_hash:
                        raise ValueError("Correction context changed")
                    qa_coverage.normalize_review(assessment["criteria"], context["coverage"])
                results.append(assessment)
            if len(results) < len(batches):
                a.check_unchanged(stage_cfg, current)
                if a.sha_file(index) != index_hash:
                    raise ValueError("Audit context changed")
                gov.atomic(cycle / "evidence/oversight-result.json", {"status": "partial", "batches": results,
                    "context_sha256": index_hash, "seconds": time.time() - started})
                return
            statuses = {r["status"] for r in results}
            result = {"status": "blocked" if "blocked" in statuses else "concerns" if "concerns" in statuses else "pass",
                      "context_sha256": index_hash, "criteria": [c for r in results for c in r["criteria"]],
                      "findings": [f for r in results for f in r["findings"]]}
        else:
            result = a.invoke(cfg, {"active": active}, root, cycle, "oversight_qa", envelope, stage, stop, track_phase=False)
        a.check_unchanged(stage_cfg, current)
        if a.sha_file(index) != index_hash or result["context_sha256"] != index_hash:
            raise ValueError("Audit context changed")
        if len(result["findings"]) > policy(cfg)["max_findings"]:
            raise ValueError("Audit exceeded finding limit")
        import change_qa
        proposals = result.get("probes", [])
        expansions = result.get("expansions", [])
        native_requests = result.get("native_requests", [])
        guest_requests = result.get("guest_requests", [])
        if guest_requests:
            if native_requests or len(guest_requests) > 2:
                raise ValueError("Choose one bounded native or guest diagnostic")
            native_requests = guest_requests
        if "final" in active["reasons"] and (proposals or expansions or native_requests):
            raise ValueError("Final review cannot substitute temporary probes for approved coverage")
        if native_requests:
            if not cfg.get("native_qa") or proposals or expansions:
                raise ValueError("Choose native diagnostics or protected diagnostics for one follow-up")
            from native_qa.integration import diagnose
            context["native_diagnostics"] = diagnose(cfg, root, a.identity(current), native_requests,
                context["definitions"], stage, current["files"], stop)
            gov.atomic(index, context)
            index_hash = a.sha_file(index)
            result = _diagnostic_followup(a, cfg, active, root, cycle, envelope, stage, stop,
                                          index, index_hash, native=True)
        diagnostic_rows = []
        if proposals or expansions:
            if cfg.get("mode") != "project" or not context.get("impact"):
                raise ValueError("Behavioral proposals require targeted project QA")
            available = {r: available_definitions[r] for r in context["available_requirements"]}
            expanded = change_qa.expand(available, expansions)
            permitted = set(context["definitions"]) | set(expanded)
            compiled = change_qa.probe_rules(cfg, proposals, permitted)
            import project_runner
            approved = project_runner.selected_checks(cfg, available)
            pairs = project_runner.protected_commands(cfg, available)
            if not pairs and compiled:
                raise ValueError("No protected worker command for diagnostics")
            commands = [p[0] for p in pairs] + [pairs[0][0] for _ in compiled]
            rules = [p[1] for p in pairs] + [{} for _ in compiled]
            indices = change_qa.expansion_checks(cfg, available, approved, expanded) if expanded else set()
            indices.update(range(len(pairs), len(commands)))
            if indices:
                rows, _ = a.run_checks(cfg, {"active": active}, root, cycle, stage_cfg, current, current,
                    {"id": active["task_id"]}, stop, "protected_commands", isolated=True,
                    commands=commands, count_rules=rules, protected_ids=list(available),
                    only_indices=indices, diagnostic_probes=proposals, continue_on_failure=True)
                summary = cycle / "evidence/protected_commands.json"
                import codex_access
                read_paths = [str(summary), *map(str, codex_access.project_check_evidence(summary, cycle))]
                diagnostic_rows = rows
            else:
                read_paths = []
            context["diagnostics"] = {"proposals": proposals, "expansions": expanded,
                "compiled": compiled, "read_paths": read_paths,
                "summary_sha256": a.sha_file(summary) if indices else None,
                "results": [{"index": r["check_index"],
                             "identity": (approved[r["check_index"]].get("expected_tests")
                                          if r["check_index"] < len(approved)
                                          else [compiled[r["check_index"] - len(approved)]["identity"]]),
                             "requirements": (approved[r["check_index"]].get("requirement_ids") or list(available)
                                              if r["check_index"] < len(approved)
                                              else [compiled[r["check_index"] - len(approved)]["requirement"]]),
                             "exit_code": r["exit_code"],
                             "worker_error": r.get("worker_error"), "collection_error": r.get("collection_error")}
                            for r in diagnostic_rows]}
            context["definitions"].update({r: available[r] for r in expanded})
            gov.atomic(index, context)
            index_hash = a.sha_file(index)
            result = _diagnostic_followup(a, cfg, active, root, cycle, envelope, stage, stop,
                                          index, index_hash)
            if diagnostic_rows:
                if a.sha_file(summary) != context["diagnostics"].get("summary_sha256", a.sha_file(summary)):
                    raise ValueError("Diagnostic evidence changed")
                codex_access.project_check_evidence(summary, cycle)
            if any(r.get("exit_code") or r.get("worker_error") or r.get("collection_error") for r in diagnostic_rows):
                if result["status"] == "pass":
                    result["status"] = "blocked"
            # Temporary probes never establish permanent final coverage.
            if len(result["findings"]) > policy(cfg)["max_findings"]:
                raise ValueError("Audit exceeded finding limit")
        # Corroborate with actual named check failures, including already-run diagnostics.
        import routed
        reproduced = {}
        if diagnostic_rows:
            for row in diagnostic_rows:
                check = routed.failed_check(a, "protected_commands", row)
                if check:
                    i = row["check_index"]
                    mapped = (approved[i].get("requirement_ids") or list(available)) if i < len(pairs) else [
                        compiled[i - len(pairs)]["requirement"]]
                    if i >= len(pairs):
                        proposal = proposals[i - len(pairs)]
                        command = cfg["change_qa"]["probe_commands"][proposal["command_id"]]
                        assertion = {k: proposal[k] for k in ("field", "operator", "expected")}
                        if command.get("assertion") != assertion:
                            continue
                        if command.get("negative_control_argv") and len(row.get("candidate_calls", [])) != 1:
                            # The candidate assertion passed and the control failed.
                            continue
                    summary = cycle / "evidence/protected_commands.json"
                    reproduced.setdefault("protected_commands", []).append({"index": i, "requirements": mapped,
                        "identities": check["tests"], "path": str(summary), "sha256": a.sha_file(summary),
                        **({"diagnostic": {"proposals": proposals, "index": i - len(pairs)}}
                           if i >= len(pairs) else {"failed_check": check})})
        if not diagnostic_rows:
            # Corroborate only the approved identities named by independent QA.
            # Opaque project commands have no trustworthy test-level selection.
            requested = {f.get("reproduction") for f in result["findings"]
                         if f["severity"] in ("critical", "high", "medium")
                         and not f.get("reproduction", "").startswith(("native:", "native-diagnostic:"))}
            task = {"id": active["task_id"]}
            ids = list(context["definitions"])
            if cfg["mode"] == "project" and requested:
                import project_runner
                approved = project_runner.selected_checks(cfg, ids)
                pairs = project_runner.protected_commands(cfg, ids)
                selections = {i: [t for t in (rule.get("expected_tests") or []) if t in requested]
                              for i, (_, rule) in enumerate(pairs)}
                selections = {i: tests for i, tests in selections.items() if tests}
                if selections:
                    rows, _ = a.run_checks(cfg, {"active": active}, root, cycle, stage_cfg, current, current,
                        task, stop, "protected_commands", isolated=True,
                        commands=[p[0] for p in pairs], count_rules=[p[1] for p in pairs],
                        protected_ids=ids, only_indices=set(selections),
                        protected_test_selections=selections, continue_on_failure=True)
                    summary = cycle / "evidence/protected_commands.json"
                    for row in rows:
                        i = row["check_index"]
                        check = routed.failed_check(a, "protected_commands", row)
                        if check:
                            reproduced.setdefault("protected_commands", []).append({"index": i,
                                "requirements": approved[i].get("requirement_ids") or ids,
                                "identities": check["tests"], "path": str(summary), "sha256": a.sha_file(summary),
                                "failed_check": check})
                    a.check_unchanged(stage_cfg, current)
            elif cfg["mode"] == "fixture" and requested:
                rows, _ = a.run_checks(cfg, {"active": active}, root, cycle, stage_cfg, current, current,
                    task, stop, "test_commands", continue_on_failure=True)
                summary = cycle / "evidence/test_commands.json"
                for i, row in enumerate(rows):
                    identity = " ".join(row.get("argv", []))
                    check = routed.failed_check(a, "test_commands", row)
                    if identity in requested and check:
                        reproduced.setdefault("test_commands", []).append({"index": i, "requirements": ids,
                            "identities": [identity], "path": str(summary), "sha256": a.sha_file(summary),
                            "failed_check": check})
                a.check_unchanged(stage_cfg, current)
        if cfg.get("native_qa"):
            from native_qa.integration import findings, corroborate, diagnostic_findings
            diagnostic_records = diagnostic_findings(cfg, root, a.identity(current), context.get("native_diagnostics", []),
                result["findings"], context["applicable_definitions"], cycle / "evidence/native-diagnostic-findings.json",
                a, stage, current["files"], stop)
            if diagnostic_records:
                reproduced["native_diagnostics"] = diagnostic_records
            corroborate(cfg, root, a.identity(current), context["native_qa"], result["findings"],
                        stage, current["files"], stop)
            proposals, native_rows = findings(cfg, root, a.identity(current), context["native_qa"],
                current["files"], available_definitions, cycle / "evidence/native-failures.json", a,
                proposed=result["findings"])
            if native_rows:
                reproduced["native_qa"] = native_rows
                remaining = max(0, policy(cfg)["max_findings"] - len(result["findings"]))
                result["findings"].extend(proposals[:remaining])
            if (any(row["status"] not in ("passed", "deferred") for row in context["native_qa"])
                    or any(row["status"] != "passed" for row in context.get("native_diagnostics", []))):
                result["status"] = "blocked"
        a.check_unchanged(stage_cfg, current)
        record = {"status": "completed", "result": result, "result_sha256": gov.digest(result), "context_sha256": index_hash,
                  "reproduced": reproduced, "seconds": time.time() - started}
        if cfg.get("native_qa"):
            # The citation index remains the exact context shown to the reviewer.
            # Store subsequent retry outcomes alongside the decision.
            record["native_retests"] = [
                {"id": row["id"], "evidence": row["evidence"], "classification": row.get("classification"),
                 "corroboration": row["corroboration"]}
                for row in context["native_qa"] + context.get("native_diagnostics", [])
                if "corroboration" in row]
    except Exception as exc:
        record = {"status": "interrupted" if stop() else "failed", "error": str(exc),
                  "seconds": time.time() - started}
    gov.atomic(cycle / "evidence" / "oversight-result.json", record)


def _functional_worker(a, cfg, root, cycle, active, current, context, stop, definitions):
    """Run the approved user scenarios once, without a second semantic review."""
    started = time.time()
    try:
        from native_qa.integration import run_review
        import routed
        stage = cycle / "stage"
        stage_cfg = a.stage_config(cfg, stage, current)
        a.check_unchanged(stage_cfg, current)
        checkpoint = a.identity(current)
        rows = run_review(cfg, root, checkpoint, stop=stop, final=True, source=stage,
                          files=current["files"], definitions=definitions)
        context["native_qa"] = rows
        if any(row["status"] != "passed" for row in rows):
            from native_qa.integration import corroborate, findings
            corroborate(cfg, root, checkpoint, rows, [], stage, current["files"], stop)
            proposals, records = findings(cfg, root, checkpoint, rows, current["files"], definitions,
                cycle / "evidence/native-failures.json", a)
            context_path = cycle / "evidence/oversight-context.json"
            gov.atomic(context_path, context)
            digest = a.sha_file(context_path)
            result = {"status": "concerns" if proposals else "blocked", "context_sha256": digest,
                      "criteria": [], "findings": proposals}
            gov.atomic(cycle / "evidence/oversight-result.json", {"status": "completed", "result": result,
                "result_sha256": gov.digest(result), "context_sha256": digest,
                "reproduced": {"native_qa": records}, "seconds": time.time() - started})
            return
        context["coverage"] = qa_coverage.functional_index(cfg, checkpoint, definitions, root,
                                                          routed.gate_identity(cfg), rows)
        index = cycle / "evidence/oversight-context.json"
        gov.atomic(index, context)
        digest = a.sha_file(index)
        criteria = []
        for rid, entry in context["coverage"]["requirements"].items():
            proofs = entry["proofs"]
            criteria.append({"id": rid, "status": "pass", "rationale": "Approved native user scenario passed with current independent evidence.",
                             "evidence": sorted(proofs), "assertions": sorted({p["assertion"] for p in proofs.values()})})
        a.check_unchanged(stage_cfg, current)
        result = {"status": "pass", "context_sha256": digest, "criteria": criteria, "findings": []}
        record = {"status": "completed", "result": result, "result_sha256": gov.digest(result),
                  "context_sha256": digest, "reproduced": {}, "seconds": time.time() - started}
    except Exception as exc:
        record = {"status": "interrupted" if stop() else "failed", "error": str(exc),
                  "seconds": time.time() - started}
    gov.atomic(cycle / "evidence/oversight-result.json", record)


def _context(q, ledger, current, reasons, state, cfg):
    start = q["last"]["checkpoint_count"] if q["last"] else 0
    previous = q["last"]["files"] if q["last"] else q["baseline_files"]
    changes = [{"path": p, "before": previous.get(p), "after": current["files"].get(p)}
               for p in sorted(set(previous) | set(current["files"]))
               if previous.get(p) != current["files"].get(p)]
    checkpoints = q["checkpoints"][start:]
    ids = {r for row in checkpoints for r in row["requirements"]}
    # The complete delivered floor is relevant to integration and final review.
    import routed
    available_scope = routed.applicable(ledger, ids)
    definitions = dict(available_scope)
    impact = None
    catalog = {}
    available = definitions
    if cfg.get("mode") == "project" and (cfg.get("change_qa") or {}).get("mode") == "targeted" and "final" not in reasons:
        import change_qa
        import project_runner
        force = "high-risk change" if high_risk(cfg, [c["path"] for c in changes]) else None
        last = q.get("last") or {}
        if (last.get("gate") != review_gate(cfg)
                or last.get("definitions_sha256") != gov.digest(ledger.get("active", {}))):
            force = force or "no applicable review of current contracts and gate"
        if not changes and not ids:
            force = force or "no scoped checkpoint changes"
        dependent_ids = set().union(*(change_qa.task_dependents(cfg, {"id": row["task"]}, available)
                                      for row in checkpoints)) if checkpoints else set()
        rules = project_runner.selected_checks(cfg, available)
        if cfg.get("native_qa"):
            from native_qa.contracts import path_matches
            paths = [change["path"] for change in changes]
            ids.update(r for check in cfg["native_qa"]["checks"]
                       if any(path_matches(path, pattern) for path in paths for pattern in check["paths"])
                       for r in check["requirements"] if r in available)
            rules = rules + [dict(c, requirement_ids=c["requirements"]) for c in cfg["native_qa"]["checks"]]
        impact = change_qa.select(cfg, available, rules,
                                  previous, current["files"], ids | dependent_ids, force, review=True)
        definitions = {r: e for r, e in available.items() if r in impact["impacted"]}
        policy_data = change_qa.policy(cfg)
        catalog = {"max_probes": policy_data.get("max_probes", 2),
                   "dependencies": change_qa.derived_mappings(cfg, available, project_runner.selected_checks(cfg, available)),
                   "behaviors": available,
                   "checks": [{"index": i, "requirement_ids": c.get("requirement_ids"),
                               "expected_tests": c.get("expected_tests"), "verification": c.get("verification")}
                              for i, c in enumerate(project_runner.selected_checks(cfg, available))],
                   "commands": {key: {"requirement_id": c.get("requirement_id"),
                       "purpose": c.get("description", key), "argv": c.get("argv"),
                       "observable_assertion": c.get("assertion"),
                       "negative_control": bool(c.get("negative_control_argv"))}
                       for key, c in policy_data.get("probe_commands", {}).items()
                       if c.get("requirement_id") in available}}
    decisions = [{"task": d["task_id"], "checkpoint": d["checkpoint"],
                  "cycle": d["cycle_id"], "validation": d.get("validation", {})}
                 for d in state["decisions"] if d.get("outcome") == "accepted"
                 and ("final" in reasons or d.get("checkpoint") in [c["checkpoint"] for c in checkpoints])]
    failures = [{k: d.get(k) for k in ("task_id", "cycle_id", "classification", "reason")}
                for d in state.get("rejections", [])[-100:]]
    return {"applicable_definitions": available_scope, "impact": impact, "diagnostic_catalog": catalog, "available_requirements": sorted(available) if impact else [],
            "previous": q["last"]["checkpoint"] if q["last"] else q["baseline"],
            "target": {k: current[k] for k in ("source_id", "tree_id", "candidate_id")},
            "reasons": reasons, "changes": changes, "definitions": definitions,
            "acceptance_criteria": {r: e["text"] for r, e in definitions.items()},
            "engineering_attempts": decisions, "rejected_attempts": failures,
            "objective": cfg.get("objective", ""),
            "roadmap": {"milestone_tasks": policy(cfg)["milestone_tasks"],
                        "requirements": state.get("queue", {}).get("requirements", {})},
            "outstanding_findings": list(q["findings"].values())}


def admit_finding(a, cfg, root, state, q, finding, current, reproduced, cycle, definitions):
    """Admit only an exactly reproduced failure within an approved task's scope."""
    import routed
    matching = [row for rows in reproduced.values() for row in rows
                if finding["reproduction"] in row["identities"]
                and set(finding["requirement_ids"]) <= set(row["requirements"])]
    if not matching or finding["severity"] in ("low", "informational"):
        return
    row = matching[0]
    path = Path(row["path"]).resolve()
    if path.parent != (cycle / "evidence").resolve() or a.sha_file(path) != row["sha256"]:
        raise ValueError("Reproduction evidence changed")
    replay = None
    native_replay = None
    if row.get("native"):
        from native_qa.integration import matches_failure, policy as native_policy, test_identity
        check = next((c for c in native_policy(cfg)["checks"] if c["id"] == row["index"]), None)
        if (not check or not matches_failure(cfg, root, a.identity(current), check["id"], row["native"])
                or set(finding["file_hashes"]) != set(row.get("files", []))
                or set(finding["requirement_ids"]) != set(check["requirements"])):
            return
        native_replay = {"id": check["id"], "identity": test_identity(native_policy(cfg), check)}
    native_diagnostic = None
    if row.get("native_diagnostic"):
        from native_qa.integration import validate_diagnostic_record
        try:
            validate_diagnostic_record(cfg, root, a.identity(current), row["native_diagnostic"], definitions)
        except (ValueError, KeyError, OSError, RuntimeError):
            return
        if set(finding["file_hashes"]) != set(row["files"]):
            return
        native_diagnostic = row["native_diagnostic"]
    if row.get("diagnostic"):
        import change_qa
        try:
            replay = change_qa.replay_binding(a, cfg, root, path, row["sha256"],
                                              row["diagnostic"]["index"], a.identity(current))
        except ValueError:
            return
        if replay["requirement"] not in finding["requirement_ids"]:
            return
    tasks = json.loads(Path(cfg["tasks_file"]).read_text(encoding="utf-8-sig"))
    if not isinstance(tasks, list):
        tasks = tasks.get("tasks", [])
    for name in finding["file_hashes"]:
        if not any(set(finding["requirement_ids"]) & set(routed.requirement_ids(t))
                   and a.scoped(name, t["scope"]) for t in tasks):
            return
    pending = state.setdefault("routed_tasks", {})
    tid = "FIX-" + finding["id"].removeprefix("QA-")
    accepted_ids = {d["task_id"] for d in state["decisions"] if d["outcome"] == "accepted"}
    for existing_id, task in pending.items():
        if (existing_id not in accepted_ids and set(task.get("requirement_ids", [])) == set(finding["requirement_ids"])
                and set(finding["file_hashes"]) <= set(task.get("scope", []))
                and not task.get("qa_finding_id")):
            finding["duplicate_of"] = existing_id
            return
    open_count = sum(bool(t.get("qa_finding_id")) and tid not in accepted_ids
                     and state.get("routed_task_status", {}).get(tid, {}).get("status") != "superseded"
                     for tid, t in pending.items())
    if tid not in pending and open_count >= policy(cfg)["max_open_repairs"]:
        return
    finding["status"] = "verified"
    finding["reproduction_evidence"] = {"path": str(path), "sha256": row["sha256"]}
    finding["assignment"] = tid
    origin = {"canonical": a.identity(current), "gate": routed.gate_identity(cfg),
              "evidence_sha256": {str(path): row["sha256"]}}
    if row.get("failed_check"):
        check = row["failed_check"]
        origin["failed_check"] = [dict(check, tests=[finding["reproduction"]]) if check["tests"] else check]
    if replay:
        origin["diagnostic_replay"] = replay
    if native_replay:
        origin["native_replay"] = native_replay
    if native_diagnostic:
        origin["native_diagnostic_replay"] = native_diagnostic
    if tid in pending:
        pending[tid].update(origin=origin, evidence=[str(path)])
        state.setdefault("routed_task_status", {}).pop(tid, None)
        return
    ids = finding["requirement_ids"]
    pending[tid] = {"id": tid, "queue": "break-fix", "summary": finding["summary"],
        "scope": sorted(finding["file_hashes"]), "criteria": [definitions[r]["text"] for r in ids],
        "requirement_ids": ids, "evidence": [str(path)], "qa_finding_id": finding["id"],
        "priority": {"critical": 100, "high": 50, "medium": 0}[finding["severity"]], "origin": origin}
    gov.append(root, {"id": gov.digest(["qa-repair", tid]), "event": "repair_admitted",
                      "task_id": tid, "finding_id": finding["id"], "checkpoint": a.identity(current)})


def tick(a, cfg, root, state, current, stop, *, complete=False):
    """Poll and schedule at coordinator boundaries. Worker never writes state.json."""
    if policy(cfg)["mode"] != "asynchronous" and not state.get("independent_qa"):
        return
    q = initialize(state, current)
    q["resolved_assignments"] = [d["task_id"] for d in state["decisions"] if d["outcome"] == "accepted"]
    ledger_path = root / "requirements.json"
    ledger = json.loads(ledger_path.read_text(encoding="utf-8")) if ledger_path.exists() else {}
    definitions = ledger.get("active", {})
    refresh_findings(q, current["files"], definitions)
    for f in q["findings"].values():
        tid = f.get("assignment")
        task = state.get("routed_tasks", {}).get(tid, {})
        if f["status"] == "superseded" and task:
            state.setdefault("routed_task_status", {})[tid] = {"status": "superseded",
                "reason": "Finding inputs changed"}
        origin = task.get("origin", {})
        if f["status"] == "verified" and task and (origin.get("canonical") != a.identity(current)
                or state.get("routed_task_status", {}).get(tid, {}).get("status") == "needs_reproduction"):
            f["status"] = "pending"
            state.setdefault("routed_task_status", {})[tid] = {"status": "needs_reproduction",
                "reason": "Checkpoint advanced after QA reproduction"}
            q["needs_recheck"] = True
    key = Path(root).resolve()
    job = _jobs.get(key)
    if q["active"] and ((job and not job["thread"].is_alive()) or
                         (not job and (Path(q["active"]["directory"]) / "evidence/oversight-result.json").is_file())):
        _jobs.pop(key, None)
        active = q["active"]
        cycle = Path(active["directory"])
        result = json.loads((cycle / "evidence/oversight-result.json").read_text(encoding="utf-8"))
        events = gov.attempt_events(root, cycle.name)
        usage = [e["usage"] for e in events if e["event"] == "phase_finished" and e.get("usage")]
        metrics = {"usage": {k: sum(u[k] for u in usage if k in u) if any(k in u for u in usage) else None
                             for k in ("input_tokens", "cached_input_tokens", "output_tokens")},
                   "model_calls": sum(e["event"] == "phase_started" for e in events)}
        if result["status"] == "partial":
            path = cycle / "evidence/oversight-result.json"
            q["coverage_resume"] = {"path": str(path), "sha256": a.sha_file(path)}
            key_attempt = active["attempt_key"]
            q["attempts"][key_attempt] -= 1
            contract = json.loads((cycle / "task-contract.json").read_text(encoding="utf-8"))
            if gov.attempt_state(root, cycle.name) == "executing":
                gov.transition(root, contract, "executing", "validating", "Checking partial audit evidence")
            gov.finish(root, {"contract": contract}, "accepted", "Partial final coverage recorded")
        elif result["status"] == "completed":
            contract = json.loads((cycle / "task-contract.json").read_text(encoding="utf-8"))
            if gov.attempt_state(root, cycle.name) == "executing":
                gov.transition(root, contract, "executing", "validating", "Checking audit evidence")
            ctx_path = cycle / "evidence/oversight-context.json"
            if a.sha_file(ctx_path) != result["context_sha256"]:
                raise ValueError("Oversight context changed")
            context = json.loads(ctx_path.read_text(encoding="utf-8"))
            if (context["target"] != active["checkpoint"]
                    or gov.digest(result["result"]) != result.get("result_sha256")
                    or result["result"].get("context_sha256") != result["context_sha256"]):
                raise ValueError("Audit result is not bound to the scheduled checkpoint")
            frozen = context["definitions"]
            raw = result["result"]
            seen = set()
            current_review = (active["checkpoint"] == a.identity(current) and active.get("gate") == review_gate(cfg)
                              and active.get("binding") == completion_binding(cfg, ledger, a.identity(current)))
            needs_recheck = False
            for proposal in raw["findings"]:
                try:
                    f = finding_record(proposal, active["checkpoint"], active["files"], frozen)
                except ValueError:
                    continue
                seen.add(f["id"])
                old = q["findings"].get(f["id"])
                if old and old["status"] != "pending":
                    continue
                if not applicable_finding(f, current["files"], definitions):
                    f["status"] = "superseded"
                else:
                    if f["severity"] in ("low", "informational"):
                        f["status"] = "maintenance" if f["severity"] == "low" else "recorded"
                    elif not current_review:
                        needs_recheck = True
                    else:
                        admit_finding(a, cfg, root, state, q, f, current,
                                      result.get("reproduced", {}), cycle, definitions)
                q["findings"][f["id"]] = f
            if "recheck" in active["reasons"] and raw["status"] == "pass" and active["checkpoint"] == a.identity(current):
                for old in q["findings"].values():
                    if old["status"] == "pending" and old.get("assignment") and old["id"] not in seen:
                        old["status"] = "superseded"
                        state.setdefault("routed_task_status", {})[old["assignment"]] = {
                            "status": "superseded", "reason": "Finding did not recur on recheck"}
            final_pass = raw["status"] == "pass" and not any(
                f["severity"] in ("critical", "high") for f in raw["findings"])
            coverage_hash = None
            coverage_error = None
            if "final" in active["reasons"] and raw["status"] == "pass":
                try:
                    if (context.get("review_gate") != active.get("gate")
                            or context.get("completion_binding") != active.get("binding")
                            or context["coverage"]["checkpoint"] != active["checkpoint"]):
                        raise ValueError("Final coverage context differs")
                    coverage_hash = qa_coverage.validate(raw.get("criteria"), context["coverage"])
                except (ValueError, KeyError, TypeError) as exc:
                    coverage_error = str(exc)
                    final_pass = False
            q.pop("coverage_resume", None)
            q["coverage_error"] = coverage_error
            if "final" in active["reasons"]:
                q["final_review_blocked"] = not (final_pass and current_review)
                q.pop("coverage_recovery", None)
                if coverage_error:
                    # A second judgment of identical evidence cannot resolve a gap.
                    q["attempts"][active["attempt_key"]] = policy(cfg)["max_attempts"]
            review = {"checkpoint": active["checkpoint"], "files": active["files"],
                      "checkpoint_count": active["checkpoint_count"],
                      "gate": active.get("gate"), "binding": active.get("binding"),
                      "result_sha256": a.sha_file(cycle / "evidence/oversight-result.json"),
                      "final": "final" in active["reasons"] and final_pass,
                      "status": "blocked" if coverage_error else
                                "concerns" if raw["status"] == "pass" and not final_pass else raw["status"],
                      "directory": str(cycle), "seconds": result["seconds"],
                      "at": gov.utc(), "reasons": active["reasons"],
                      "coverage_sha256": coverage_hash, "coverage_error": coverage_error}
            diagnostics = context.get("diagnostics", {})
            review["definitions_sha256"] = gov.digest(ledger.get("active", {}))
            review["diagnostics"] = {"probes": diagnostics.get("proposals", []),
                                     "expansions": diagnostics.get("expansions", {}),
                                     "results": diagnostics.get("results", [])}
            review.update(metrics)
            q["reviews"].append(review)
            if raw["status"] == "pass" and final_pass:
                q["last"] = review
                q["reviewed_seconds"] = active["active_seconds"]
            q["request_seen"] = active.get("request")
            q["needs_recheck"] = needs_recheck or ("recheck" in active["reasons"] and not current_review)
            gov.finish(root, {"contract": contract}, "accepted", "Audit evidence recorded")
        else:
            if "final" in active["reasons"]:
                q["final_review_blocked"] = True
                q["coverage_error"] = result.get("error") or "Final review incomplete"
            q["interrupted"].append({"checkpoint": active["checkpoint"], "status": result["status"],
                                     "directory": str(cycle), "seconds": result.get("seconds", 0), **metrics})
            contract = json.loads((cycle / "task-contract.json").read_text(encoding="utf-8"))
            gov.finish(root, {"contract": contract}, "interrupted", "Audit did not complete")
        q["active"] = None
        import isolated_worker
        if isolated_worker.pending(cycle):
            state["reconciliation_required"] = True
        a.write_json(root / "state.json", state)
    if q["active"] or stop() or policy(cfg)["mode"] != "asynchronous":
        return
    request_id = requested(root)
    # A requested retry of blocked final coverage must enter the actual final
    # boundary, rather than be consumed by an earlier routine audit tick.
    if (not complete and q.get("final_review_blocked") and request_id
            and request_id != q.get("request_seen") and ledger.get("lifecycle")
            and all(value in ("delivered", "superseded") for value in ledger["lifecycle"].values())):
        return
    gate = review_gate(cfg) if complete else None
    binding = completion_binding(cfg, ledger, a.identity(current)) if complete else None
    reasons = triggers(cfg, q, a.identity(current), complete=complete, request=request_id, gate=gate)
    if complete and (q.get("last") or {}).get("binding") != binding and "final" not in reasons:
        reasons.append("final")
    if not reasons:
        return
    context = _context(q, ledger, current, reasons, state, cfg)
    if "milestone" in reasons and separated(cfg):
        plan = json.loads(Path(cfg["approved_plan"]["path"]).read_text(encoding="utf-8-sig"))
        milestone = next(c for c in reversed(q["checkpoints"])
                         if c["checkpoint"] == a.identity(current) and c["task"] in plan["qa_milestones"])
        refs = plan["qa_milestones"][milestone["task"]]
        if not cfg.get("native_qa") or not all(
                (ledger.get("implemented", {}).get(rid) or ledger.get("verification", {}).get(rid, {})).get("definition")
                == gov.digest(ledger["active"][rid]) for rid in refs):
            return
        context["definitions"] = qa_coverage.user_definitions(
            cfg, {rid: ledger["active"][rid] for rid in refs})
        if not context["definitions"]:
            return
        context["milestone"] = milestone["task"]
    if "final" in reasons:
        import routed
        try:
            if separated(cfg):
                if not cfg.get("native_qa"):
                    raise ValueError("Approved independent user scenarios are unavailable")
                functional_ready(ledger, cfg)
                context["definitions"] = qa_coverage.user_definitions(cfg, ledger.get("active", {}))
            else:
                context["coverage"] = qa_coverage.build(a, cfg, root, state, ledger, a.identity(current),
                                                        routed.gate_identity(cfg), publish=True)
        except (ValueError, KeyError, OSError) as exc:
            q["coverage_error"] = str(exc)
            q["coverage_recovery"] = "verification"
            a.write_json(root / "state.json", state)
            return
        context.update(review_gate=gate, completion_binding=binding)
        q.pop("coverage_recovery", None)
    target_key = gov.digest([a.identity(current), reasons, review_gate(cfg), binding,
                             context.get("coverage") if "final" in reasons else None,
                             *([request_id] if set(reasons) & {"milestone", "final"} and request_id != q["request_seen"] else [])])
    attempts = q["attempts"].get(target_key, 0)
    if attempts >= policy(cfg)["max_attempts"]:
        return
    cycle = root / "runs" / ("cycle-000000-" + uuid.uuid4().hex[:8])
    a.create_cycle(cycle)
    (cycle / "evidence").mkdir()
    tid = "AUDIT-" + uuid.uuid4().hex[:12]
    current_policy = a.current_policy(cfg, root)
    bound = gov.contract({"id": tid, "scope": ["audit/"], "criteria": ["Review accepted checkpoint"]},
                         a.identity(current), uuid.uuid4().hex, cycle.name, policy=current_policy["version"],
                         limits={"model_calls": 62 if "final" in reasons else 2,
                                 "phase_seconds": policy(cfg)["phase_seconds"]})
    active = {"cycle_id": cycle.name, "directory": str(cycle), "stage": str(cycle / "stage"),
              "task_id": tid, "run_id": bound["run_id"], "contract": bound,
              "policy": current_policy, "started_epoch": time.time(),
              "checkpoint": a.identity(current), "files": current["files"],
              "gate": gate or review_gate(cfg), "binding": binding or completion_binding(cfg, ledger, a.identity(current)),
              "checkpoint_count": len(q["checkpoints"]), "active_seconds": q["active_seconds"],
              "reasons": reasons, "request": request_id, "attempt_key": target_key}
    if "final" in reasons and q.get("coverage_resume"):
        active["resume"] = q["coverage_resume"]
    q["active"] = active
    q["attempts"][target_key] = attempts + 1
    a.write_json(cycle / "task-contract.json", bound)
    gov.transition(root, bound, None, "assigned", "Independent checkpoint audit")
    gov.transition(root, bound, "assigned", "executing", "Read-only oversight")
    a.write_json(root / "state.json", state)
    try:
        a.make_stage(cfg, current, cycle / "stage", cycle, stop)
    except Exception:
        gov.finish(root, {"contract": bound}, "interrupted", "Snapshot preparation failed")
        q["interrupted"].append(dict(active, status="interrupted"))
        q["active"] = None
        a.write_json(root / "state.json", state)
        return
    event = threading.Event()
    def cancelled():
        return event.is_set() or stop() or time.time() - active["started_epoch"] >= gov.LIMITS["task_seconds"]
    thread = threading.Thread(target=_worker, args=(a, cfg, root, cycle, active, current, context, cancelled,
                                                     ledger.get("active", {})),
                              name="independent-qa", daemon=True)
    _jobs[key] = {"thread": thread, "stop": event, "cycle": cycle.resolve()}
    thread.start()


def shutdown(a, cfg, root, state, *, drain=False):
    job = _jobs.pop(Path(root).resolve(), None)
    if job:
        wait_started = time.monotonic()
        if not drain:
            job["stop"].set()
        job["thread"].join()
        if drain and not state.get("reconciliation_required"):
            current = a.snapshot(cfg)
            tick(a, cfg, root, state, current, lambda: True)
            q = state.get("independent_qa")
            if q:
                q["foreground_wait_seconds"] = q.get("foreground_wait_seconds", 0) + time.monotonic() - wait_started
        a.write_json(root / "state.json", state)


def release_check(a, cfg, root, state):
    """Read-only release gate against the live source, ledger and pinned QA evidence."""
    import routed
    if cfg.get("observe_unittest_baseline"):
        import baseline_observation
        try:
            baseline = a.load_json(root / "unittest-baseline.json")
            baseline_observation.verify_evidence(a, baseline)
            if (baseline["checkpoint"] != state.get("checkpoint") or baseline["gate"] != routed.gate_identity(cfg)
                    or any(row["failed"] for row in baseline["observations"])):
                return False, "The complete delivered unittest floor requires a passing observation"
        except (OSError, ValueError, KeyError, TypeError):
            return False, "The complete delivered unittest floor requires valid evidence"
    if cfg.get("native_qa") and (cfg.get("independent_qa") or {}).get("mode",
            "asynchronous" if cfg.get("mode") == "project" else "synchronous") != "asynchronous":
        return False, "Native release verification requires asynchronous QA"
    current = a.snapshot(cfg)
    checkpoint = a.identity(current)
    if state.get("active") or state.get("reconciliation_required") or state.get("checkpoint") != checkpoint:
        return False, "Source or supervisor state requires reconciliation"
    ledger_path = root / "requirements.json"
    if not ledger_path.is_file():
        return False, "No requirements ledger"
    ledger = json.loads(ledger_path.read_text(encoding="utf-8"))
    tasks = []
    if cfg.get("tasks_file"):
        tasks = json.loads(Path(cfg["tasks_file"]).read_text(encoding="utf-8-sig"))
        if isinstance(tasks, dict):
            tasks = tasks["tasks"]
    # Synchronization is in memory only. No coordinator state is written here.
    try:
        live, _ = routed.requirements(cfg, root, current=checkpoint, persist=False, planned_tasks=tasks)
    except (ValueError, OSError):
        return False, "Current requirement definitions differ"
    if gov.digest(live) != gov.digest(ledger):
        return False, "Current requirement definitions or evidence are stale"
    accepted = {(d["task_id"], d.get("task_signature")) for d in state.get("decisions", [])
                if d.get("outcome") == "accepted"}
    if any((task["id"], a.task_signature(task)) not in accepted for task in tasks):
        return False, "Current task contracts require verification"
    binding = completion_binding(cfg, ledger, checkpoint)
    if not separated(cfg) and not routed.lifecycle_summary(ledger)["verified_current"]:
        return False, "Requirements remain unverified"
    acceptance = (qa_coverage.user_definitions(cfg, ledger.get("active", {}))
                  if separated(cfg) else ledger.get("active", {}))
    for rid, definition in acceptance.items():
        for platform in definition.get("native_platforms", []):
            if (not any(rid in check["requirements"] and check["platform"] == platform
                        for check in (cfg.get("native_qa") or {}).get("checks", []))
                    and (cfg.get("native_qa") or {}).get("guest_acceptance", {}).get(rid) != platform):
                return False, "Required native platform has no approved check: " + rid
    gate = routed.gate_identity(cfg)
    for rid, status in ([] if separated(cfg) else ledger["lifecycle"].items()):
        if status == "delivered":
            proof = ledger["verification"].get(rid, {})
            if proof.get("candidate") != checkpoint or proof.get("gate_sha256") != gate:
                return False, "Requirements evidence is stale"
    mode = policy(cfg)["mode"]
    if mode == "disabled":
        return False, "Independent QA is disabled"
    if mode == "synchronous":
        for decision in reversed(state.get("decisions", [])):
            if decision.get("outcome") == "accepted" and decision.get("checkpoint") == checkpoint:
                proof = decision.get("validation", {}).get("independent_qa", {})
                path = Path(proof.get("path") or proof.get("evidence_path") or "")
                if (path.is_file() and path.resolve().is_relative_to((root / "runs").resolve())
                        and a.sha_file(path) == proof.get("sha256")):
                    result = json.loads(path.read_text(encoding="utf-8"))
                    if (result.get("passed") is True and result.get("candidate") == checkpoint
                            and decision.get("validation", {}).get("completion_binding") == binding):
                        if cfg.get("mode") == "project":
                            try:
                                qa_coverage.build(a, cfg, root, state, ledger, checkpoint, gate)
                            except (ValueError, OSError, KeyError, TypeError):
                                return False, "Current candidate verification evidence is missing or stale"
                        return True, "Applicable full-floor synchronous QA passed"
                break
        return False, "No applicable full-floor synchronous QA"
    q = state.get("independent_qa") or {}
    last = q.get("last") or {}
    if (not view(state) or not view(state)["release_ready"] or last.get("gate") != review_gate(cfg)
            or last.get("binding") != binding):
        return False, "Applicable final independent review required"
    path = Path(last["directory"]) / "evidence/oversight-result.json"
    if not path.resolve().is_relative_to((root / "runs").resolve()) or a.sha_file(path) != last.get("result_sha256"):
        return False, "Final independent review evidence changed"
    result = json.loads(path.read_text(encoding="utf-8"))
    if result.get("status") != "completed" or result.get("result", {}).get("status") != "pass":
        return False, "Final independent review did not pass"
    try:
        context_path = path.parent / "oversight-context.json"
        if a.sha_file(context_path) != result.get("context_sha256"):
            return False, "Final review context changed"
        context = json.loads(context_path.read_text(encoding="utf-8"))
        if cfg.get("native_qa"):
            from native_qa.integration import release_ready
            native_definitions = (qa_coverage.user_definitions(cfg, ledger["active"]) if separated(cfg)
                                  else __import__("routed").applicable(ledger, []))
            if not release_ready(cfg, root, checkpoint, context.get("native_qa", []), native_definitions):
                return False, "Required native platform verification is missing or stale"
        if separated(cfg):
            functional_ready(ledger, cfg)
            index = qa_coverage.functional_index(cfg, checkpoint, acceptance, root,
                                                 routed.gate_identity(cfg), context.get("native_qa", []))
        else:
            index = qa_coverage.build(a, cfg, root, state, ledger, checkpoint, routed.gate_identity(cfg))
        if (context.get("coverage") != index or context.get("review_gate") != review_gate(cfg)
                or context.get("completion_binding") != binding
                or result["result"].get("context_sha256") != result["context_sha256"]
                or gov.digest(result["result"]) != result.get("result_sha256")
                or qa_coverage.validate(result["result"].get("criteria"), index) != last.get("coverage_sha256")
                or not last.get("coverage_sha256")):
            return False, "Fresh criterion-level final review required"
    except (ValueError, KeyError, OSError, TypeError):
        return False, "Fresh criterion-level final review required"
    return True, "Final independent review covers the current candidate"


def requirement_status(a, cfg, root, state, ledger):
    """Project current independent results without creating another approval ledger.

    Only the release gate's revalidated exact-candidate coverage can establish
    final functional verification. Historical implementation is shown separately.
    """
    if not separated(cfg):
        return {}
    import routed
    gate = routed.gate_identity(cfg)
    checkpoint = state.get("checkpoint")
    result = {}
    for rid, definition in ledger.get("active", {}).items():
        record = ledger.get("implemented", {}).get(rid) or ledger.get("verification", {}).get(rid, {})
        valid = (record.get("definition") == gov.digest(definition) and bool(record.get("evidence_sha256"))
                 and record.get("gate_sha256") == gate and bool(record.get("candidate")))
        result[rid] = {"implemented": valid, "implementation_candidate": record.get("candidate") if valid else None,
                       "independent_verified": False, "proofs": []}
    ready, _ = release_check(a, cfg, root, state)
    if not ready:
        return result
    last = state["independent_qa"]["last"]
    context = json.loads((Path(last["directory"]) / "evidence/oversight-context.json").read_text(encoding="utf-8"))
    for rid, entry in context["coverage"]["requirements"].items():
        if rid in result:
            result[rid].update(independent_verified=True, proofs=sorted(entry["proofs"]))
    return result


def view(state, now=None):
    q = state.get("independent_qa")
    if not q:
        return None
    last = q.get("last")
    counts = dict.fromkeys(SEVERITIES, 0)
    statuses = dict.fromkeys(("pending", "verified", "maintenance", "recorded", "resolved", "superseded"), 0)
    assignments = 0
    high_verified = False
    for finding in q.get("findings", {}).values():
        severity, status = finding["severity"], finding["status"]
        if severity in counts:
            counts[severity] += 1
        if status in statuses:
            statuses[status] += 1
        assignments += bool(finding.get("assignment"))
        high_verified |= status == "verified" and severity in ("critical", "high")
    tokens = dict.fromkeys(("input_tokens", "cached_input_tokens", "output_tokens"))
    seconds = calls = 0
    for review in q.get("reviews", []) + q.get("inline_reviews", []) + q.get("interrupted", []):
        seconds += review.get("seconds", 0)
        calls += review.get("model_calls", 0)
        for key, total in tokens.items():
            value = review.get("usage", {}).get(key)
            if value is not None:
                tokens[key] = (total or 0) + value
    from datetime import datetime
    elapsed = max(0, (now or time.time()) - datetime.fromisoformat(last["at"]).timestamp()) if last else None
    lag = len(q["checkpoints"]) - (last or {}).get("checkpoint_count", 0)
    release_ready = bool(last and last.get("final") and last.get("coverage_sha256")
                         and not q.get("final_review_blocked") and last["checkpoint"] == state.get("checkpoint")
                         and not high_verified)
    return {"active": {k: q["active"].get(k) for k in ("task_id", "checkpoint", "reasons")} if q.get("active") else None,
            "last_review": {k: last.get(k) for k in ("checkpoint", "at", "status", "final")} if last else None,
            "last_completed_review": ({k: q["reviews"][-1].get(k) for k in ("checkpoint", "at", "status")}
                                      if q.get("reviews") else None),
            "seconds_since_review": elapsed, "sprints_since_review": lag, "coverage_lag": lag,
            "active_seconds_since_review": q["active_seconds"] - q["reviewed_seconds"],
            "findings_by_severity": counts, "finding_statuses": statuses, "break_fix_assignments": assignments,
            "tokens": tokens, "operating_seconds": seconds, "model_calls": calls,
            "diagnostics": (q["reviews"][-1].get("diagnostics", {}) if q.get("reviews") else {}),
            "coverage_error": q.get("coverage_error"), "release_ready": release_ready,
            "reviews": len(q.get("reviews", []))}
