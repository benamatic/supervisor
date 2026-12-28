"""Historical v0.3 QA metadata, read-only projections and compatibility helpers."""
from pathlib import Path
import fnmatch
import json
import time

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
LEGACY_EXECUTION_NOTICE = (
    "Legacy independent QA execution requires the profile's compatible pinned v0.3.x release. "
    "The v2 workflow uses functional_qa and the deterministic sprint coordinator."
)


def owned_cycle(root):
    """No in-process legacy audit workers are launched by v0.4."""
    return None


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
    import hashlib
    root = Path(__file__).parent
    reviewers = {name: hashlib.sha256((root / name).read_bytes()).hexdigest()
                 for name in ("agency.py", "qa_coverage.py", "qa_oversight.py")}
    return gov.digest([4, qa_coverage.VERSION, qa_coverage.BATCH_SIZE, routed.gate_identity(cfg), policy(cfg),
                       reviewers, "typed-native-v1"])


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
    """Retired legacy scheduling entry point."""
    raise ValueError(LEGACY_EXECUTION_NOTICE)


def triggers(cfg, q, current, *, complete=False, request=None, gate=None):
    """Retired legacy scheduling entry point."""
    raise ValueError(LEGACY_EXECUTION_NOTICE)


def applicable_finding(finding, files, definitions):
    return (all(files.get(path) == digest for path, digest in finding["file_hashes"].items())
            and all(rid in definitions and gov.digest(definitions[rid]) == digest
                    for rid, digest in finding["requirement_hashes"].items()))


def blocked_paths(q, paths, files, definitions):
    """Retired legacy scheduling entry point."""
    raise ValueError(LEGACY_EXECUTION_NOTICE)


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
    """Retired legacy scheduling entry point."""
    raise ValueError(LEGACY_EXECUTION_NOTICE)


def recover(root, state):
    """Retired legacy scheduling entry point."""
    raise ValueError(LEGACY_EXECUTION_NOTICE)


def request_path(root):
    return Path(root) / "qa-request.json"


def request(root):
    """Retired legacy scheduling entry point."""
    raise ValueError(LEGACY_EXECUTION_NOTICE)


def requested(root):
    path = request_path(root)
    return json.loads(path.read_text(encoding="utf-8")).get("id") if path.exists() else None


def _diagnostic_followup(a, cfg, active, root, cycle, envelope, stage, stop, index,
                         index_hash, *, native=False):
    """Retired legacy scheduling entry point."""
    raise ValueError(LEGACY_EXECUTION_NOTICE)


def _worker(a, cfg, root, cycle, active, current, context, stop, available_definitions):
    """Retired legacy scheduling entry point."""
    raise ValueError(LEGACY_EXECUTION_NOTICE)


def _functional_worker(a, cfg, root, cycle, active, current, context, stop, definitions):
    """Retired legacy scheduling entry point."""
    raise ValueError(LEGACY_EXECUTION_NOTICE)


def _context(q, ledger, current, reasons, state, cfg):
    """Retired legacy scheduling entry point."""
    raise ValueError(LEGACY_EXECUTION_NOTICE)


def admit_finding(a, cfg, root, state, q, finding, current, reproduced, cycle, definitions):
    """Retired legacy scheduling entry point."""
    raise ValueError(LEGACY_EXECUTION_NOTICE)


def tick(a, cfg, root, state, current, stop, *, complete=False):
    """Retired legacy scheduling entry point."""
    raise ValueError(LEGACY_EXECUTION_NOTICE)


def shutdown(a, cfg, root, state, *, drain=False):
    """Retired legacy scheduling entry point."""
    raise ValueError(LEGACY_EXECUTION_NOTICE)


def release_check(a, cfg, root, state):
    """Retired legacy scheduling entry point."""
    return False, LEGACY_EXECUTION_NOTICE


def requirement_status(a, cfg, root, state, ledger):
    """Retired legacy scheduling entry point."""
    raise ValueError(LEGACY_EXECUTION_NOTICE)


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
