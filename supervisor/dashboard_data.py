"""Read-only, bounded projections of Supervisor records for the operations UI."""
from __future__ import annotations

from collections import Counter, defaultdict
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import sqlite3
import threading
import time

import governance
from agency import AgencyError, config_from, task_signature
from kpi_projection import timestamp as stamp, percentage, union_time


HISTORY_LIMIT = 200
FILE_LIMIT = 8 * 1024 * 1024
LEDGER_LIMIT = 32 * 1024 * 1024
CYCLE = re.compile(r"cycle-\d{6,}-[a-zA-Z0-9_-]{1,64}\Z")
IDENTIFIER = re.compile(r"[a-zA-Z0-9_.:-]{1,100}\Z")
ROLE_NAMES = {
    "plan": "Coordinator", "synthesize": "Coordinator", "research": "Researcher",
    "integration": "Integration engineer", "break-fix": "Break-fix engineer",
    "repair": "Break-fix engineer", "review": "Reviewer", "preflight": "Reviewer",
    "integrate": "Reviewer", "verify": "QA tester", "qa": "QA tester",
    "routed_qa": "QA tester", "close": "QA tester", "oversight_qa": "QA oversight",
}
TERMINAL = {"accepted", "failed", "blocked", "quarantined", "interrupted", "transferred"}
REQUIREMENT_STATES = {"planned", "in_progress", "delivered", "regressed", "blocked", "superseded", "awaiting_verification"}
SECRET_VALUES = tuple(value for key, value in os.environ.items()
                      if re.search(r"(?i)(token|password|secret|credential|api[_-]?key)", key) and len(value) >= 8)


def identifier(value):
    return value if isinstance(value, str) and IDENTIFIER.fullmatch(value) and text(value) == value else None


def model_identifier(value):
    return value if (isinstance(value, str) and re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_./:-]{0,160}", value)
                     and not re.search(r"(?i)(?:sk-|ghp_|github_pat_)", value)) else None


def text(value, limit=600):
    """Only use this on operator-facing task/spec text, never on agent logs."""
    if not isinstance(value, str):
        return ""
    for secret in SECRET_VALUES:
        value = value.replace(secret, "[redacted]")
    value = re.sub(r"(?i)(?:[a-z]:[\\/]|\\\\|(?<!\w)/(?:home|users|tmp|var|etc|mnt|opt|root|private)/)[^\s<>\"']+", "[path]", value)
    value = re.sub(r"(?i)\b(?:gh[pousr]_[a-z0-9_]{15,}|github_pat_[a-z0-9_]+|sk-[a-z0-9_-]{12,}|eyJ[a-z0-9_-]+\.[a-z0-9_-]+\.[a-z0-9_-]+)\b", "[redacted]", value)
    value = re.sub(r"(?i)\b(?:authorization|password|passwd|api[_ -]?key|token|secret|credential)\s*[:=]\s*(?:bearer\s+)?(?:\"[^\"]*\"|'[^']*'|[^\s,;]+)", "[redacted]", value)
    value = re.sub(r"(?i)https?://[^\s/]+@[^\s]+", "[redacted URL]", value)
    value = re.sub(r"(?<![\w:/])/(?:[^\s<>\"']+)", "[path]", value)
    return " ".join(value.split())[:limit]


def obj(value):
    return value if isinstance(value, dict) else {}


def rows(value):
    return [row for row in value if isinstance(row, dict)] if isinstance(value, list) else []


def ids(value):
    return list(dict.fromkeys(x for v in value if (x := identifier(v)))) if isinstance(value, list) else []


def number(value):
    return value if type(value) in (int, float) and 0 <= value < 10**15 else None


def elapsed(start, end):
    return round(end - start, 1) if start is not None and end is not None and end >= start else None


def iso(value):
    return datetime.fromtimestamp(value, timezone.utc).isoformat() if value is not None else None


def phase_role(phase):
    return ROLE_NAMES.get(phase.split(".", 1)[0]) if isinstance(phase, str) else None


def blocker_category(record):
    category = {"resource": "Waiting for approved resource", "operator": "Operator decision required",
                "dependency": "Unmet dependency"}.get(obj(record).get("kind"))
    if category:
        return category
    reason = str(obj(record).get("reason", "")).lower()
    for words, category in (("observation selection:|observation request", "QA observation selection incomplete"),
                             ("qa review protocol unavailable|qa reviewer unavailable", "QA reviewer unavailable"),
                             ("observation collection unavailable|observation unavailable", "QA observation execution unavailable"),
                             ("observation measured an application mismatch", "Independent assertion mismatch"),
                             ("evidence insufficient|sufficiency review", "QA evidence incomplete"),
                             ("missing mapped native evidence", "Required native proof pending"),
                             ("retry budget|unsuccessful fixes|repair limit|deadline|budget exhausted", "Retry or time budget exhausted"),
                             ("dependen", "Unmet dependency"), ("issue|tracker", "Tracker unavailable or issue changed"),
                             ("specification|contract|planning input|supersed", "Plan or contract changed"),
                             ("reconciliation|ownership|worker boundary|lease", "Recovery or reconciliation required"),
                             ("qa|assertion|protected|checks failed|validation", "Independent verification failed"),
                             ("integration routed", "Linked repair required"), ("scope|unauthorized", "Scope or authorization violation")):
        if re.search(words, reason):
            return category
    return "Recorded blocker" if reason else None


def requirement_status(rid, definition, lifecycle, verification, current, gate, state,
                       associated, blocks, active_tasks):
    """Project the coordinator's current verification and scheduling state."""
    status = lifecycle.get(rid, "planned")
    verified = obj(verification.get(rid))
    if status == "delivered":
        if (state.get("reconciliation_required") or not current or verified.get("status") != "verified"
                or verified.get("candidate") != current or verified.get("definition") != governance.digest(definition)
                or (verified.get("gate_sha256") is not None and verified["gate_sha256"] != gate)):
            status = "awaiting_verification"
    elif status not in ("regressed", "superseded"):
        if associated and all(tid in blocks for tid in associated):
            status = "blocked"
        elif any(tid in active_tasks for tid in associated):
            status = "in_progress"
        elif status == "open":
            status = "awaiting_verification"
    return status if status in REQUIREMENT_STATES else "awaiting_verification"


def pid_alive(pid):
    if type(pid) is not int or pid <= 0:
        return None
    if os.name == "nt":
        import ctypes
        from ctypes import wintypes
        kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
        kernel.OpenProcess.restype = wintypes.HANDLE
        kernel.GetExitCodeProcess.argtypes = [wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD)]
        kernel.CloseHandle.argtypes = [wintypes.HANDLE]
        handle = kernel.OpenProcess(0x1000, False, pid)
        if not handle:
            return False if ctypes.get_last_error() == 87 else None
        try:
            code = wintypes.DWORD()
            return code.value == 259 if kernel.GetExitCodeProcess(handle, ctypes.byref(code)) else None
        finally:
            kernel.CloseHandle(handle)
    try:
        os.kill(pid, 0)
        return True
    except ProcessLookupError:
        return False
    except PermissionError:
        return None


def signature(path):
    try:
        info = path.stat()
        return info.st_mtime_ns, info.st_size, info.st_ino
    except FileNotFoundError:
        return None


def check_projection(check, group, index, summary):
    """Project the shared command result fields for current and historical views."""
    code = check.get("exit_code")
    unavailable = (check.get("worker_error") or check.get("collection_error")
                   or check.get("integrity_error") or type(code) is not int)
    return {"group": group, "number": index + 1,
            "status": "unavailable" if unavailable else "pass" if code == 0 else "fail",
            "test_count": number(check.get("test_count")),
            "worker_record_sha256": check.get("worker_record_sha256"),
            "reused": bool(check.get("reused_from") or summary.get("reused_from"))
                      if check.get("worker_record_sha256") else None,
            "seconds": number(check.get("seconds")),
            "host_batch_seconds": number(check.get("host_batch_seconds")),
            "command_exit_code": check.get("command_exit_code", code),
            "integrity_error": text(check.get("integrity_error")),
            "collection_error": bool(check.get("collection_error"))}


def criterion_projection(qa):
    """Use the same sanitized criterion observations in both dashboard views."""
    return [{"id": rid, "status": c["status"]} for c in rows(qa.get("criteria"))
            if (rid := identifier(c.get("id"))) and c.get("status") in ("pass", "fail", "blocked")]


def qa_status(qa):
    return "pass" if qa.get("passed") is True else "fail" if qa.get("passed") is False else None


def attempt_contract(sprint, contract, decision=None):
    """Apply the same approved task identity to recent and retained attempts."""
    sprint["revision"] = (identifier(contract.get("task_revision")) or identifier(contract.get("acceptance_sha256"))
                          or sprint.get("revision") or identifier(obj(decision).get("task_signature")))
    sprint["task"] = identifier(contract.get("task_id")) or sprint.get("task")
    sprint["requirements"] = ids(contract.get("requirement_ids"))
    lineage = obj(contract.get("lineage"))
    sprint["lineage"] = {k: identifier(lineage.get(k)) for k in ("parent_task", "parent_signature", "parent_cycle")}
    if contract.get("queue") in ("integration", "break-fix"):
        sprint["queue"] = contract["queue"]


def resource_values(metrics):
    """Extract numeric resource measurements without exposing paths or logs."""
    values = {}
    for name in ("seconds", "check_seconds", "host_batch_seconds", "retained_check_seconds", "fresh_check_receipts",
                 "retained_check_receipts", "fresh_host_batches", "unknown_check_measurements", "promotion_seconds", "proposal_wait_seconds",
                 "engineering_seconds", "serial_verification_seconds"):
        value = number(metrics.get(name))
        if value is not None:
            values[name] = value
    for group, names in (("staging", ("seconds", "files_copied", "bytes_copied", "files_hashed", "bytes_hashed")),
                         ("batch_resources", ("seconds", "files_hashed", "bytes_hashed")),
                         ("worker_resources", ("files_copied", "bytes_copied", "files_hashed", "bytes_hashed",
                                               "worker_seconds", "appcontainer_launches", "setup_seconds", "command_seconds"))):
        for name in names:
            value = number(obj(metrics.get(group)).get(name))
            if value is not None:
                values[group + "." + name] = value
    for phase, value in obj(metrics.get("phase_seconds")).items():
        role = phase_role(phase)
        value = number(value)
        if role and value is not None:
            key = "role_seconds." + role
            values[key] = values.get(key, 0) + value
    return values


def sprint_history_point(sprint, criteria, qa, qa_bound, index, reqs, definitions, seen_delivered, test_counts):
    """Project one cycle's delivery and regression history against prior verified requirements."""
    aid = sprint["id"]
    failed = {c["id"] for c in criteria if c["status"] == "fail"}
    regression = len(failed & seen_delivered) if criteria else None
    verified = sprint["status"] == "accepted" and qa_bound and qa.get("passed") is True and index and criteria
    if verified:
        seen_delivered.update(c["id"] for c in criteria if c["status"] == "pass")
        sprint["verified_requirements"] = [rid for rid in seen_delivered if rid in index and rid in reqs and
                                            governance.digest(index[rid]) == governance.digest(definitions[rid])]
    else:
        sprint["verified_requirements"] = []
    point = {"label": aid.split("-")[1], "sprint": aid, "verified": len(sprint["verified_requirements"]) if verified else None,
                           "test_rate": percentage(test_counts["pass"], test_counts["pass"] + test_counts["fail"]), "regressions": regression,
                           "seconds": sprint["seconds"] if sprint["status"] in TERMINAL else None,
                           "tokens": sum(sprint["tokens"][k] or 0 for k in ("input_tokens", "output_tokens")) if any(sprint["tokens"][k] is not None for k in ("input_tokens", "output_tokens")) else None,
                           "accepted": 1 if sprint["status"] == "accepted" else 0 if sprint["status"] in ("failed", "blocked") else None,
                           "queue": sprint["queue"], "status": sprint["status"]}
    return point, regression


def command_evidence(load, aid, validation, *, detailed):
    """Project command receipts consistently for recent and historical views."""
    checks = []
    passed = failed = 0
    for group in ("validation_commands", "test_commands", "protected_commands"):
        summary = load(group + ".json", obj(validation.get(group)).get("sha256"))
        for index, check in enumerate(rows(summary.get("results"))):
            item = check_projection(check, group, index, summary)
            if not detailed:
                item["host_stem"] = check.get("host_stem")
            else:
                item["host_batch_id"] = aid + "/" + check["host_stem"] if (
                    check.get("worker_record_sha256") and check.get("host_stem")) else None
                if group == "protected_commands":
                    worker = load(f"{group}-{index}.worker.json", check.get("worker_record_sha256"))
                    expected = ids(worker.get("expected_tests"))
                    actual = ids(worker.get("executed_test_identities"))
                    failed_ids = ids(worker.get("failed_test_identities"))
                    if worker and (item["status"] == "pass" or "failed_test_identities" in worker):
                        passed += len(set(actual) & set(expected))
                        failed += len(set(failed_ids) & set(expected))
                    if worker and worker.get("worker_released") is True and worker.get("exit_code") == check.get("exit_code"):
                        item["assertions"] = [text(x) for x in expected]
                        item["unpassed_assertions"] = [text(x) for x in expected if x not in actual] if item["status"] == "fail" else []
            checks.append(item)
    return checks, passed, failed


def scope_tasks(tasks, definitions, accepted_tasks):
    """Resolve task criteria once and maintain the requirement-to-task index."""
    task_map = {}
    associated = defaultdict(list)
    for task in tasks:
        tid = identifier(task.get("id"))
        if not tid:
            continue
        criteria = task.get("criteria", [])
        criteria = criteria if isinstance(criteria, list) else []
        linked = ids(task.get("requirement_ids")) or [f"{tid}:C{i+1}" for i in range(len(criteria))]
        for rid, criterion in zip(linked, criteria):
            existing = obj(definitions.get(rid))
            if not existing:
                definitions[rid] = {"id": rid, "text": criterion, "version": "1", "origin": "task"}
            elif existing.get("origin") == "task" and existing.get("text") != criterion:
                definitions[rid] = dict(existing, text=criterion)
        for rid in linked:
            associated[rid].append(tid)
        task_map[tid] = {"id": tid, "title": text(task.get("summary")), "requirements": linked,
                         "dependencies": ids(task.get("dependencies")),
                         "queue": task.get("queue") if task.get("queue") in ("integration", "break-fix") else "integration",
                         "accepted": (tid, task_signature(task)) in accepted_tasks}
    return task_map, associated


def scope_requirements(definitions, associated, config, ledger, current, gate, state, blocks, active_tasks):
    """Project requirement status and protected test names from approved definitions."""
    checks = [(bool(check.get("requirement_ids")), set(ids(check.get("requirement_ids"))), ids(check.get("expected_tests")))
              for check in rows(obj(config.get("protected_suite")).get("checks"))]
    lifecycle, verification = obj(ledger.get("lifecycle")), obj(ledger.get("verification"))
    reqs = {}
    for rid, definition in definitions.items():
        if not identifier(rid) or not isinstance(definition, dict):
            continue
        tasks = associated[rid]
        status = requirement_status(rid, definition, lifecycle, verification, current, gate, state,
                                    tasks, blocks, active_tasks)
        tests = dict.fromkeys(test for restricted, required, names in checks if not restricted or rid in required for test in names)
        reqs[rid] = {"id": rid, "text": text(definition.get("text")), "version": identifier(definition.get("version")),
                     "status": status, "tasks": tasks, "invariant": definition.get("invariant") is True,
                     "protected_tests": list(tests)}
    return reqs


def scope_status(task_map, reqs, active_tasks, blocks, block_records, accepted_ids):
    """Resolve delivery before dependency and requirement blocking."""
    for task in task_map.values():
        complete = task["accepted"] and bool(task["requirements"]) and all(
            reqs.get(rid, {}).get("status") == "delivered" for rid in task["requirements"])
        task["status"] = ("delivered" if complete else "in_progress" if task["id"] in active_tasks else
                          "blocked" if task["id"] in blocks else "pending")
        task["blocker"] = blocker_category(block_records.get(task["id"])) if task["status"] == "blocked" else None
    for task in task_map.values():
        if task["status"] == "pending" and any(
                task_map[dep]["status"] != "delivered" if dep in task_map else dep not in accepted_ids
                for dep in task["dependencies"]):
            task["status"] = "blocked"
            task["blocker"] = "Unmet dependency"
    for req in reqs.values():
        if req["status"] == "planned" and req["tasks"] and all(
                task_map[t]["status"] == "blocked" for t in req["tasks"]):
            req["status"] = "blocked"

def scope_matrix(reqs, definitions, native, approved_plan, coverage, current):
    """Index platform obligations once, then match current independently bound proof."""
    platforms = defaultdict(set)
    for check in rows(native.get("checks")):
        for rid in ids(check.get("requirements")):
            if check.get("platform"):
                platforms[rid].add(check["platform"])
    for rid, platform in obj(native.get("guest_acceptance")).items():
        if platform:
            platforms[rid].add(platform)
    required = obj(native.get("required_platforms"))
    approved = approved_plan.get("live_requirements", {})
    matrix = []
    for rid, req in reqs.items():
        if req["status"] == "superseded":
            continue
        obligations = (set(obj(definitions.get(rid)).get("native_platforms", [])) |
                       set(approved.get(rid, [])) | set(required.get(rid, [])) | platforms[rid])
        entry = obj(coverage.get(rid))
        valid = req["status"] == "delivered" and entry.get("definition") == governance.digest(definitions[rid])
        proofs = rows(list(obj(entry.get("proofs")).values())) if valid else []
        for platform in sorted(obligations or {"host"}):
            matched = sum(p.get("platform") == platform if platform != "host" else not p.get("platform") for p in proofs)
            matrix.append({"criterion": rid, "title": req["text"], "platform": platform,
                           "status": "verified" if matched else "awaiting_verification",
                           "candidate": identifier(current.get("candidate_id")),
                           "proofs": matched, "requirement_status": req["status"]})
    return matrix


class SnapshotReader:
    """A stable in-memory view; never writes or repairs supervisor records."""

    def __init__(self, profile):
        self.profile = Path(profile).resolve()
        self.lock = threading.Lock()
        self.cache = {}
        self.last_good = None
        self.checked = {}
        self.last_collect = 0
        self.history_pages = []
        self.history_root = None
        self.event_root = None
        self.v2_state_path = None
        self.v2_state_signature = None
        self.event_offset = 0
        self.event_id = None
        self.event_groups = defaultdict(list)
        self.cycle_projections = {}
        self.resource_projections = {}
        self.kpi_inputs = None

    def read(self, path, *, limit=FILE_LIMIT, loader=None):
        path = Path(path)
        before = signature(path)
        self.checked[path] = before
        if before is None:
            return None
        if not path.is_file() or (limit is not None and before[1] > limit):
            raise ValueError("Record exceeds dashboard read boundary")
        cached = self.cache.get(path)
        if cached and cached[0] == before:
            return cached[1]
        digest = None
        if loader:
            data = loader()
        else:
            with path.open("rb") as stream:
                raw = stream.read() if limit is None else stream.read(limit + 1)
            if limit is not None and len(raw) > limit:
                raise ValueError("Record exceeds dashboard read boundary")
            data = json.loads(raw.decode("utf-8-sig"))
            digest = hashlib.sha256(raw).hexdigest()
        if signature(path) != before:
            raise ValueError("Record changed while reading")
        self.cache[path] = (before, data, digest)
        return data

    def state_file(self, root, *parts, **kwargs):
        path = root.joinpath(*parts)
        # A cycle directory or evidence file must never redirect into unrelated data.
        if path.resolve() != path or not path.is_relative_to(root):
            raise ValueError("Linked state record")
        return self.read(path, **kwargs)

    def configured_path(self, config, key):
        value = config.get(key)
        return (self.profile.parent / value).resolve() if isinstance(value, str) and value else None

    def evidence_record(self, root, aid, name, expected=None):
        path = root / "runs" / aid / "evidence" / name
        value = self.state_file(root, "runs", aid, "evidence", name)
        if expected is not None and (path not in self.cache or self.cache[path][2] != expected):
            return {}
        return obj(value)

    def review_records(self, root, review):
        """Validate both review yields once, using the hashes of the parsed bytes."""
        directory = Path(review.get("directory", "")).resolve()
        if (directory.parent != (root / "runs").resolve() or not CYCLE.fullmatch(directory.name)
                or not review.get("result_sha256")):
            return {}, {}
        result = self.evidence_record(root, directory.name, "oversight-result.json", review["result_sha256"])
        if not result.get("context_sha256"):
            return {}, {}
        context = self.evidence_record(root, directory.name, "oversight-context.json", result["context_sha256"])
        return result, context

    def history_unchanged(self):
        if self.v2_state_path is not None:
            return signature(self.v2_state_path) == self.v2_state_signature
        try:
            return governance.cursor(self.event_root) == (self.event_offset, self.event_id)
        except (OSError, ValueError, sqlite3.Error):
            return False

    def snapshot(self):
        with self.lock:
            if (self.last_good and self.history_unchanged()
                    and all(signature(path) == old for path, old in self.checked.items())
                    and (not self.last_good["metrics"].get("active_assignments") or
                         time.monotonic() - self.last_collect < 2)):
                return dict(self.last_good, observed_at=iso(time.time()))
            for _ in range(2):
                self.checked = {}
                try:
                    view = self.collect()
                    if (not self.history_unchanged() or
                            any(signature(path) != old for path, old in self.checked.items())):
                        raise ValueError("State changed while collecting")
                    self.cache = {p: v for p, v in self.cache.items() if p in self.checked}
                    self.last_good = view
                    self.last_collect = time.monotonic()
                    return view
                except (OSError, ValueError, TypeError, KeyError, AttributeError, OverflowError, RuntimeError, sqlite3.Error):
                    continue
            if self.last_good:
                return dict(self.last_good, stale=True, notice="Records are being updated or could not be verified. Showing the last consistent snapshot.")
            return {"available": False, "stale": True, "notice": "Waiting for readable, consistent supervisor records."}

    def scope_projection(self, *, root, config, state, ledger, spec, tasks, current,
                         accepted_tasks, accepted_ids, active_tasks, blocks, block_records, approved_plan):
        """Project approved scope and checkpoint-bound criterion coverage."""
        routed = obj(state.get("routed_tasks"))
        superseded = {tid for tid, status in obj(state.get("routed_task_status")).items()
                      if obj(status).get("status") == "superseded"}
        tasks += [task for tid, task in routed.items() if tid not in superseded and isinstance(task, dict)]
        gate = None
        verification = obj(ledger.get("verification"))
        if verification:
            try:
                normalized = config_from(self.profile, validate=False)
                from routed import gate_identity
                gate = gate_identity(normalized)
            except (AgencyError, OSError, ValueError, TypeError, KeyError):
                pass
        definitions = dict(obj(ledger.get("active")))
        for entry in rows(spec.get("requirements")):
            if identifier(entry.get("id")):
                definitions[entry["id"]] = dict(entry, origin="spec")
        task_map, associated = scope_tasks(tasks, definitions, accepted_tasks)
        reqs = scope_requirements(definitions, associated, config, ledger, current, gate, state, blocks, active_tasks)
        scope_status(task_map, reqs, active_tasks, blocks, block_records, accepted_ids)
        coverage = {}
        review = obj(obj(state.get("independent_qa")).get("last"))
        if gate and review.get("checkpoint") == current and review.get("status") == "pass":
            _, context = self.review_records(root, review)
            index = obj(context.get("coverage"))
            if index.get("checkpoint") == current and index.get("gate") == gate:
                coverage = obj(index.get("requirements"))
        native = obj(config.get("native_qa"))
        matrix = scope_matrix(reqs, definitions, native, approved_plan, coverage, current)
        return tasks, task_map, reqs, definitions, native, matrix

    def cycle_projection(self, *, root, state, decisions, active_cycles, dead_cycles, task_map, now):
        """Project retained lifecycle events once per cycle, caching terminal results."""
        grouped = dict(self.event_groups)

        def index_cycle(aid, grouped):
            if isinstance(aid, str) and CYCLE.fullmatch(aid):
                grouped.setdefault(aid, [])

        for decision in decisions + rows(state.get("rejections")):
            aid = decision.get("cycle_id")
            index_cycle(aid, grouped)

        def include_active_cycles(grouped):
            for aid in active_cycles:
                if CYCLE.fullmatch(aid):
                    grouped.setdefault(aid, [])

        include_active_cycles(grouped)

        def index_decisions():
            decision_records = {d.get("cycle_id"): d for d in decisions}
            decision_cycles = set(decision_records)
            rejection_records = {d.get("cycle_id"): d for d in rows(state.get("rejections"))}
            return decision_records, decision_cycles, rejection_records

        decision_records, decision_cycles, rejection_records = index_decisions()
        reject_cycles = set(rejection_records)
        sprints, intervals, roles = [], [], defaultdict(list)
        usage_fields = ("input_tokens", "output_tokens", "cached_input_tokens")
        usage_totals = {key: [] for key in usage_fields}
        model_calls = 0

        def can_reuse_projection(cached, cache_key, aid):
            return cached and cached[0] == cache_key and aid not in active_cycles

        def resolve_transition(history, aid, decision_cycles, reject_cycles):
            transition = [e for e in history if e.get("event") == "transition"]
            last = transition[-1] if transition else {}
            status = last.get("to")
            if aid in decision_cycles:
                status = "accepted"
            elif not status and aid in reject_cycles:
                status = "failed"
            elif not status and aid in active_cycles:
                status = "executing"
            status = (
                status
                if status in TERMINAL | {"assigned", "executing", "validating", "prepared"}
                else "unknown"
            )
            return transition, last, status

        def terminal_time(status, last, aid, history):
            return (
                stamp(last.get("at"))
                if status in TERMINAL
                else now
                if aid in active_cycles and aid not in dead_cycles
                else stamp(history[-1].get("at"))
                if aid in dead_cycles and history
                else None
            )

        def measure_queue_wait(transition):
            queue_wait = None
            assigned = next((stamp(e.get("at")) for e in transition if e.get("to") == "assigned"), None)
            executing = next((stamp(e.get("at")) for e in transition if e.get("to") == "executing"), None)
            if assigned is not None and executing is not None and executing >= assigned:
                queue_wait = round(executing - assigned, 1)
            return queue_wait

        def event_role(event, role):
            return identifier(event.get("role")) or role or "unknown"

        def accumulate_usage(usage_fields, usage, totals):
            for key in usage_fields:
                value = number(usage.get(key))
                if value is not None:
                    totals[key].append(value)

        def add_phase_event(role, phase, phases, event):
            if role and phase in phases:
                phases[phase]["finished"] = iso(stamp(event.get("at")))
                phases[phase]["observed_model"] = identifier(event.get("model"))

        def resolve_task(last, active, decision):
            return identifier(last.get("task_id") or active.get("task_id") or decision.get("task_id"))

        def finalize_phases(phases, aid, status, contributions, task_id):
            for phase in phases.values():
                phase["active"] = (
                    phase["finished"] is None
                    and aid in active_cycles
                    and aid not in dead_cycles
                    and status not in TERMINAL
                )
                phase["seconds"] = elapsed(
                    stamp(phase["started"]),
                    stamp(phase["finished"]) if phase["finished"] else now if phase["active"] else None,
                )
                phase["phase"] = phase["phase"].split(".", 1)[0]
                contributions.append(dict(phase, task=task_id, sprint=aid, sprint_status=status))

        def sprint_record():
            return {
                "id": aid,
                "task": task_id,
                "status": status,
                "started": iso(start),
                "finished": iso(end) if status in TERMINAL else None,
                "assignment_wait_seconds": queue_wait,
                "revision": identifier(decision.get("task_signature") or last.get("contract_hash")),
                "candidate": identifier(
                    decision.get("checkpoint", {}).get("candidate_id")
                    if isinstance(decision.get("checkpoint"), dict)
                    else last.get("candidate_id")
                ),
                "classification": identifier(rejection_records.get(aid, {}).get("classification")),
                "seconds": elapsed(start, end),
                "queue": task_map.get(task_id, {}).get("queue"),
                "model_calls": calls if history else None,
                "tokens": {k: sum(v) if v else None for k, v in totals.items()},
                "contributions": list(phases.values()),
                "invocations": invocations,
            }

        def cache_terminal_cycle():
            if status in TERMINAL and aid not in active_cycles:
                self.cycle_projections[aid] = (cache_key, (sprint, start, end, contributions, totals, calls))

        def update_terminal_history(history, aid):
            if sprint["status"] in TERMINAL and history:
                resource_key = history[-1]["id"]
                if self.resource_projections.get(aid, (None,))[0] != resource_key:
                    result_path = root / "runs" / aid / "result.json"
                    result = obj(self.state_file(root, "runs", aid, "result.json"))
                    self.checked.pop(result_path, None)
                    self.resource_projections[aid] = (
                        resource_key,
                        resource_values(obj(result.get("sprint_metrics"))),
                    )

        for aid, history in sorted(grouped.items(), key=lambda x: int(x[0].split("-")[1])):
            decision = decision_records.get(aid, {})
            active = active_cycles.get(aid, {})
            task_hint = decision.get("task_id") or active.get("task_id")
            cache_key = (history[-1]["id"] if history else None, len(history), bool(aid in decision_cycles),
                         aid in reject_cycles, task_hint, task_map.get(task_hint, {}).get("queue"))
            cached = self.cycle_projections.get(aid)
            if can_reuse_projection(cached, cache_key, aid):
                sprint, start, end, contributions, totals, calls = cached[1]
            else:
                transition, last, status = resolve_transition(history, aid, decision_cycles, reject_cycles)
                start = stamp(history[0].get("at")) if history else stamp(active.get("started_at"))
                end = terminal_time(status, last, aid, history)
                queue_wait = measure_queue_wait(transition)
                phases, totals, calls = {}, {key: [] for key in usage_fields}, 0
                invocations = []
                for event in history:
                    phase = event.get("phase")
                    role = phase_role(phase)
                    if event.get("event") == "phase_started":
                        calls += 1
                        if role:
                            phases[phase] = {"role": role, "phase": phase, "started": iso(stamp(event.get("at"))), "finished": None}
                            phases[phase]["requested_model"] = identifier(event.get("requested_model"))
                            phases[phase]["reasoning_effort"] = identifier(event.get("reasoning_effort"))
                    elif event.get("event") == "phase_finished":
                        usage = obj(event.get("usage"))
                        invocations.append({
                            "role": event_role(event, role),
                            "engine": identifier(event.get("engine")) or "unknown",
                            "provider": identifier(event.get("provider")) or "unknown",
                            "observed_provider": identifier(event.get("observed_provider")),
                            "terminal": event.get("terminal") if type(event.get("terminal")) is bool else None,
                            "invocation_status": identifier(event.get("invocation_status")),
                            "model": model_identifier(event.get("model")) or "unknown",
                            "observed_model": model_identifier(event.get("observed_model") or event.get("model")),
                            "engine_version": identifier(event.get("tool_version")),
                            "connection_revision": identifier(event.get("connection_revision")),
                            "requested_model": model_identifier(event.get("requested_model") or obj(event.get("selection")).get("model")),
                            "connection": identifier(event.get("connection") or obj(event.get("selection")).get("connection")),
                            "settings_revision": identifier(event.get("settings_revision")),
                            "session": identifier(event.get("session_id")),
                            "phase": identifier(phase),
                            "finished": iso(stamp(event.get("at"))),
                            "candidate": identifier(event.get("candidate_id")),
                            "attempt": aid,
                            "usage": {k: number(usage.get(k)) for k in usage_fields},
                            "cost": number(event.get("cost_usd")),
                        })
                        accumulate_usage(usage_fields, usage, totals)
                        add_phase_event(role, phase, phases, event)
                task_id = resolve_task(last, active, decision)
                contributions = []
                finalize_phases(phases, aid, status, contributions, task_id)
                sprint = sprint_record()
                cache_terminal_cycle()
            update_terminal_history(history, aid)
            if elapsed(start, end) is not None:
                intervals.append((start, end))
            model_calls += calls
            for key in usage_fields:
                usage_totals[key].extend(totals[key])
            for phase in contributions:
                roles[phase["role"]].append(phase)
            sprints.append(dict(sprint))
        return sprints, intervals, roles, usage_totals, model_calls, decision_records, rejection_records

    def recent_evidence(self, *, root, recent, decision_records, rejection_records,
                        task_map, blocks, reqs, definitions):
        """Project hash-bound evidence and behavioral counters for the recent window."""
        # The event ledger counts proposal work once. Serial verification cycles retain provenance for display.
        # Revision identity belongs to the approved contract, including older
        # attempts outside the recent detail window.
        evidence = {}
        seen_delivered = set()
        history_points = []
        checks_passed = checks_failed = test_passed = test_failed = 0
        assertion_passed = assertion_failed = 0
        observed_regressions = 0
        for sprint in recent:
            aid = sprint["id"]
            read = lambda *parts: obj(self.state_file(root, "runs", aid, *parts))
            contract = read("task-contract.json")
            result = read("result.json")
            validation = obj(decision_records.get(aid, {}).get("validation"))
            qa = self.evidence_record(root, aid, "qa-decision.json", obj(validation.get("independent_qa")).get("sha256"))
            qa_bound = bool(obj(validation.get("independent_qa")).get("sha256"))
            index = read("evidence", "requirements-index.json")
            proposal = read("engineering-proposal.json")
            if isinstance(proposal.get("proposal_cycle"), str) and CYCLE.fullmatch(proposal["proposal_cycle"]):
                sprint["proposal"] = proposal["proposal_cycle"]
            attempt_contract(sprint, contract, decision_records.get(aid))
            sprint["objective"] = text(contract.get("objective")) or task_map.get(sprint["task"], {}).get("title", "")
            sprint["blocked"] = sprint["task"] in blocks
            sprint["blocker"] = blocker_category(rejection_records.get(aid)) or task_map.get(sprint["task"], {}).get("blocker")
            sprint["qa"] = qa_status(qa)
            criteria = criterion_projection(qa)
            summaries, passed, failed = command_evidence(
                lambda name, expected: self.evidence_record(root, aid, name, expected), aid, validation, detailed=True)
            assertion_passed += passed
            assertion_failed += failed
            check_counts = Counter(c["status"] for c in summaries)
            test_counts = Counter(c["status"] for c in summaries if c["group"] != "validation_commands")
            checks_passed += check_counts["pass"]
            checks_failed += check_counts["fail"]
            test_passed += test_counts["pass"]
            test_failed += test_counts["fail"]
            for field, status in (("checks_passed", "pass"), ("checks_failed", "fail"), ("checks_unavailable", "unavailable")):
                sprint[field] = check_counts[status] if summaries else None
            sprint["failed_assertions"] = [name for item in summaries for name in item.get("unpassed_assertions", [])][:100]
            point, regression = sprint_history_point(sprint, criteria, qa, qa_bound, index, reqs, definitions,
                                                      seen_delivered, test_counts)
            history_points.append(point)
            observed_regressions += regression or 0
            rejection = rejection_records.get(aid, {})
            local_ref = obj(validation.get("local_verification")).get("sha256") or rejection.get("local_verification_sha256")
            local = self.evidence_record(root, aid, "local-verification.json", local_ref) if local_ref else {}
            observations = [{"id": identifier(row.get("requirement_id")), "status": row.get("status"),
                             "command_exit_code": row.get("command_exit_code", row.get("exit_code")),
                             "integrity_error": text(row.get("integrity_error")), "reused": bool(row.get("reused_from") or row.get("shared_observation"))}
                            for row in rows(local.get("rows"))]
            evidence[aid] = {"id": aid, "qa": sprint["qa"], "qa_reason": text(rejection.get("reason")),
                             "local_observations": observations, "qa_binding": "verified" if qa_bound and qa else "unbound",
                             "criteria": criteria, "checks": summaries,
                             "delivery": sprint["status"] == "accepted", "result_recorded": bool(result)}
        return (evidence, seen_delivered, history_points, checks_passed, checks_failed,
                test_passed, test_failed, assertion_passed, assertion_failed, observed_regressions)

    def change_projection(self, root, state):
        """Read the latest accepted, hash-bound change review."""
        decision = next((d for d in reversed(state.get("decisions", []))
                         if d.get("outcome") == "accepted"), {})
        ref = obj(obj(decision.get("validation")).get("change_qa"))
        if not ref or not ref.get("sha256"):
            return None
        aid = decision["cycle_id"]
        expected = (root / "runs" / aid / "evidence/change-qa.json").resolve()
        if Path(ref.get("path", "")).resolve() != expected:
            return None
        report = self.evidence_record(root, aid, "change-qa.json", ref["sha256"])
        if not report:
            return None
        checks = report.get("checks", [])
        counts = Counter(c["status"] for c in checks)
        return {"impacted": report.get("impacted", []), "fallback": report.get("fallback"),
                "executed": counts["executed"], "reused": counts["carried_forward"], "checks": checks}

    def native_projection(self, root, config, state):
        """Project current registration and the last recorded native review."""
        native_view = None
        if config.get("native_qa"):
            native = config["native_qa"]
            install = (self.profile.parent / native["install_root"]).resolve()
            registration = obj(self.read(install / "capabilities.json"))
            registered = obj(registration.get("registered"))
            native_view = {"capabilities": sorted(registered), "unavailable": sorted(obj(registration.get("unavailable"))),
                           "checks": [], "leases": [], "recorded_checkpoint": None}
            native_view["setup_seconds"] = {name: row.get("setup_seconds") for name, row in registered.items()
                                           if isinstance(row, dict) and "setup_seconds" in row}
            db_path = root / "native-qa/native.sqlite"
            self.checked[db_path] = signature(db_path)
            if db_path.is_file():
                try:
                    with sqlite3.connect(db_path.as_uri() + "?mode=ro", uri=True) as db:
                        native_view["leases"] = [dict(zip(("platform", "state", "memory_mb"), row)) for row in db.execute(
                            "SELECT platform,state,memory FROM leases WHERE state!='closed' LIMIT 64")]
                except sqlite3.Error:
                    native_view["resource_status"] = "Unavailable"
            reviews = rows(obj(state.get("independent_qa")).get("reviews"))
            if reviews:
                _, context = self.review_records(root, reviews[-1])
                if context:
                    native_view["recorded_checkpoint"] = context.get("target")
                    checks = context.get("native_qa", [])
                    native_view["counts"] = {k: checks[0].get(k) for k in
                        ("available_count", "applicable_count", "selected_count", "executed_count", "reused_count",
                         "review_seconds")} if checks else {}
                    native_view["checks"] = [{k: row.get(k) for k in ("id", "platform", "status", "reused", "selection",
                                                "build_resolution_seconds", "acquisition_seconds")}
                                             | {"timings": obj(obj(row.get("observation")).get("timings"))}
                                             for row in checks]
            native_view["required"] = [{"id": x["id"], "platform": x["platform"]} for x in native.get("checks", [])]
        return native_view

    def older_exchanges(self):
        """Read archived exchanges on demand without expanding the polling snapshot."""
        from supervisor.supervisor_feed import exchange
        config = obj(self.read(self.profile))
        if config.get("profile_version") != 2:
            return [], False
        root = self.configured_path(config, "state_dir")
        state = obj(self.state_file(root, "state.json", limit=LEDGER_LIMIT))
        runs = root / "runs"
        if not runs.is_dir() or runs.is_symlink():
            return [], False
        rows, incomplete = [], False
        for folder in sorted(p for p in runs.iterdir() if p.is_dir() and CYCLE.fullmatch(p.name))[:-HISTORY_LIMIT]:
            try:
                assignment = obj(self.state_file(root, "runs", folder.name, "assignment.json"))
                item = exchange(self, folder, assignment, state)
                if item:
                    rows.append(item)
            except (OSError, ValueError, KeyError, TypeError):
                incomplete = True
        return rows, incomplete

    def collect_v2(self, config, root):
        """Transport presentation derived from the shared deterministic status."""
        from supervisor.completion import project_status
        from kpi_projection import sprint_v2_metrics

        state_path = root / "state.json"
        state_signature = signature(state_path)
        projection = project_status(config)
        if signature(state_path) != state_signature:
            raise ValueError("v2 project state changed while collecting dashboard projection")
        self.v2_state_path = state_path
        self.v2_state_signature = state_signature
        self.history_root = root
        self.history_pages = []
        self.kpi_inputs = None
        criteria = projection.get("criterion_projection", [])
        status_labels = {"passed": "delivered", "owner_checked": "delivered", "failed": "regressed",
                         "blocked": "blocked", "skipped": "unverified", "pending": "awaiting_verification",
                         "deferred": "awaiting_verification"}
        requirements = [
            {"id": row["id"], "text": row["expected"], "tasks": [row["ledger"]["sprint_id"]] if row["ledger"].get("sprint_id") else [],
             "status": status_labels[row["ledger"]["status"]],
             "protected_tests": [], "outcome_id": row["outcome_id"]}
            for row in criteria
        ]
        matrix = [
            {"criterion": row["id"], "title": row["expected"], "platform": row["target"]["platform"],
             "status": "verified" if row["ledger"]["status"] == "passed" else row["ledger"]["status"],
             "candidate": row["ledger"].get("candidate_manifest_sha256")}
            for row in criteria
        ]
        from supervisor.supervisor_feed import exchange, position
        recorded_cycles = defaultdict(list)
        state = obj(self.state_file(root, "state.json", limit=LEDGER_LIMIT))
        messages = []
        omitted = False
        runs = root / "runs"
        if runs.is_dir() and not runs.is_symlink():
            for directory in sorted((p for p in runs.iterdir() if p.is_dir() and CYCLE.fullmatch(p.name)),
                                    key=lambda p: p.name)[-HISTORY_LIMIT:]:
                try:
                    assignment = obj(self.state_file(root, "runs", directory.name, "assignment.json"))
                    item = exchange(self, directory, assignment, state)
                    if item:
                        messages.append(item)
                except (OSError, ValueError, KeyError, TypeError):
                    omitted = True
                    continue
                sprint_id = assignment.get("sprint_id")
                assignment_id = assignment.get("assignment_id")
                if (sprint_id in projection.get("sprints", {}) and
                        assignment_id in projection["sprints"][sprint_id].get("assignments", [])):
                    recorded_cycles[sprint_id].append(directory.name)
        sprints = [
            {"id": sprint["id"], "task": sprint["goal"],
             "status": projection["sprints"][sprint["id"]]["disposition"],
             "strategy": projection["sprints"][sprint["id"]]["strategy"],
             "cycle_ids": recorded_cycles[sprint["id"]],
             "cycle_id": recorded_cycles[sprint["id"]][-1] if recorded_cycles[sprint["id"]] else None}
            for sprint in projection.get("roadmap", [])
        ]
        metrics = sprint_v2_metrics(projection)
        return {**projection, "sprint_position": position(projection, state),
                "agent_history": messages, "history_incomplete": omitted,
                "sprint_state": projection.get("sprints", {}),
                "sprints": sprints, "requirements": requirements, "qa_matrix": matrix,
                "metrics": metrics, "tasks": [], "milestones": [], "roles": [],
                "history": [], "evidence": {}, "native_qa": {}, "change_qa": {},
                "kpis": {}, "engine_metrics": [],
                "observed_at": iso(time.time()), "stale": False, "has_records": bool(criteria),
                "notice": projection.get("reason")}

    def collect(self):
        config = obj(self.read(self.profile))
        root = self.configured_path(config, "state_dir")
        if root is None:
            raise ValueError("Missing profile state directory")
        if config.get("profile_version") == 2:
            return self.collect_v2(config, root)
        self.v2_state_path = None
        self.v2_state_signature = None
        raw_state = self.state_file(root, "state.json", limit=None)
        raw_ledger = self.state_file(root, "requirements.json", limit=None)

        def validate_raw_state(raw_state, raw_ledger):
            if raw_state is not None and (
                not isinstance(raw_state, dict)
                or raw_state.get("version") != 1
                or not isinstance(raw_state.get("decisions"), list)
            ):
                raise ValueError("Invalid supervisor state record")
            if raw_ledger is not None and (
                not isinstance(raw_ledger, dict)
                or raw_ledger.get("version") not in (1, 2)
                or not isinstance(raw_ledger.get("active"), dict)
            ):
                raise ValueError("Invalid requirement record")

        validate_raw_state(raw_state, raw_ledger)
        self.history_root = root
        state = obj(raw_state)
        ledger = obj(raw_ledger)
        control = obj(self.state_file(root, "control.json"))

        def read_new_events(root):
            if self.event_root != root:
                self.event_root, self.event_offset, self.event_id = root, 0, None
                self.event_groups.clear()
                self.cycle_projections.clear()
                self.resource_projections.clear()
            offset, last_id, additions = governance.events_since(root, self.event_offset, self.event_id)
            if offset != self.event_offset:
                self.event_groups.clear()
                self.cycle_projections.clear()
                self.resource_projections.clear()
            return offset, last_id, additions

        offset, last_id, additions = read_new_events(root)

        def index_event(aid, event):
            if isinstance(aid, str) and CYCLE.fullmatch(aid):
                self.event_groups[aid].append(event)

        for event in additions:
            aid = event.get("attempt_id")
            index_event(aid, event)
        self.event_offset = offset + len(additions)
        self.event_id = last_id
        events = self.event_offset
        task_path = self.configured_path(config, "tasks_file")
        spec_path = self.configured_path(config, "requirements_file")

        def load_task_spec(task_path, spec_path):
            tasks = self.read(task_path) if task_path else None
            tasks = rows(tasks.get("tasks")) if isinstance(tasks, dict) else rows(tasks)
            spec = obj(self.read(spec_path)) if spec_path else {}
            return tasks, spec

        tasks, spec = load_task_spec(task_path, spec_path)
        binding = obj(config.get("approved_plan"))
        roadmap = None
        plan = {}
        if binding.get("path") and binding.get("sha256"):
            path = (self.profile.parent / binding["path"]).resolve()
            def load_approved():
                with path.open("rb") as stream:
                    raw = stream.read(FILE_LIMIT + 1)
                if len(raw) > FILE_LIMIT or hashlib.sha256(raw).hexdigest() != binding["sha256"]:
                    raise ValueError("Approved plan changed")
                return json.loads(raw.decode("utf-8-sig"))
            # The approval hash is part of the cache key, so always verify this small file.
            self.cache.pop(path, None)
            plan = obj(self.read(path, loader=load_approved))
            roadmap = plan.get("roadmap")
        now = time.time()
        current = obj(state.get("checkpoint"))

        def classify_active_cycles(state):
            claims = obj(state.get("engineering_claims"))
            actives = [obj(state.get("active")), *(obj(obj(c).get("active")) for c in claims.values())]
            active_tasks = {a.get("task_id") for a in actives if a.get("task_id")}
            active_cycles = {a.get("cycle_id"): a for a in actives if a.get("cycle_id")}
            dead_cycles = {
                aid for aid, active in active_cycles.items() if pid_alive(active.get("pid")) is False
            }
            return active_tasks, active_cycles, dead_cycles

        active_tasks, active_cycles, dead_cycles = classify_active_cycles(state)

        def filter_decisions(state):
            return [d for d in rows(state.get("decisions")) if d.get("outcome") == "accepted"]

        decisions = filter_decisions(state)

        def classify_tasks(decisions, state, current, config):
            accepted_tasks = {(d.get("task_id"), d.get("task_signature")) for d in decisions}
            accepted_ids = {d.get("task_id") for d in decisions}
            block_records = {
                tid: b
                for tid, b in obj(state.get("task_blocks")).items()
                if obj(b).get("permanent")
                or (current.get("tree_id") and obj(b).get("tree_id") == current["tree_id"])
            }
            current_blockers = obj(state.get("queue")).get(
                "blockers", obj(state.get("last_result")).get("blockers")
            )
            block_records.update(
                {
                    b["id"]: b
                    for b in rows(current_blockers) + rows(config.get("blockers"))
                    if identifier(b.get("id"))
                }
            )
            return accepted_tasks, accepted_ids, block_records

        accepted_tasks, accepted_ids, block_records = classify_tasks(decisions, state, current, config)
        blocks = set(block_records)
        tasks, task_map, reqs, definitions, native, matrix = self.scope_projection(
            root=root, config=config, state=state, ledger=ledger, spec=spec, tasks=tasks,
            current=current, accepted_tasks=accepted_tasks, accepted_ids=accepted_ids,
            active_tasks=active_tasks, blocks=blocks, block_records=block_records, approved_plan=plan)
        (sprints, intervals, roles, usage_totals, model_calls,
         decision_records, rejection_records) = self.cycle_projection(
            root=root, state=state, decisions=decisions, active_cycles=active_cycles,
            dead_cycles=dead_cycles, task_map=task_map, now=now)
        # Older cycles still retain their approved contract identity.
        recent = sprints[-HISTORY_LIMIT:]
        for sprint in sprints[:-HISTORY_LIMIT]:
            contract = obj(self.state_file(root, "runs", sprint["id"], "task-contract.json"))
            attempt_contract(sprint, contract)
        (evidence, seen_delivered, history_points, checks_passed, checks_failed, test_passed,
         test_failed, assertion_passed, assertion_failed, observed_regressions) = self.recent_evidence(
            root=root, recent=recent, decision_records=decision_records, rejection_records=rejection_records,
            task_map=task_map, blocks=blocks, reqs=reqs, definitions=definitions)

        def index_proposals(recent):
            return {s["proposal"] for s in recent if "proposal" in s}

        proposals = index_proposals(recent)
        resources = Counter()
        for _, values in self.resource_projections.values():
            resources.update(values)

        def classify_sprints(rejection_records):
            return Counter(
                r.get("classification") or "unclassified" for r in rejection_records.values()
            )

        classifications = classify_sprints(rejection_records)

        def count_outcomes(reqs, sprints):
            counts = Counter(r["status"] for r in reqs.values())
            total = len(reqs) - counts["superseded"]
            outcomes = Counter(s["status"] for s in sprints)
            return counts, total, outcomes

        counts, total, outcomes = count_outcomes(reqs, sprints)

        def count_queues(sprints, proposals):
            return Counter(
                s["queue"]
                for s in sprints
                if s["queue"] and s["id"] not in proposals and s["status"] != "transferred"
            )

        queue_totals = count_queues(sprints, proposals)
        accepted_count = sum(t["status"] == "delivered" for t in task_map.values())
        attempts = defaultdict(list)

        def count_first_passes(recent, rejection_records, attempts):
            for sprint in recent:
                rejection = rejection_records.get(sprint["id"], {})
                if rejection.get("classification") in ("scheduling", "infrastructure", "cancelled"):
                    continue
                if (
                    sprint["task"]
                    and sprint.get("revision")
                    and sprint["status"] in ("accepted", "failed", "blocked")
                ):
                    attempts[(sprint["task"], sprint["revision"])].append(sprint["status"])
            finished_tasks = {tid for tid, values in attempts.items() if "accepted" in values}
            first_pass = sum(attempts[tid][0] == "accepted" for tid in finished_tasks)
            return finished_tasks, first_pass

        finished_tasks, first_pass = count_first_passes(recent, rejection_records, attempts)

        def count_retries(attempts):
            return sum(
                any(v in ("failed", "blocked") for v in values[:-1]) for values in attempts.values()
            )

        retried = count_retries(attempts)
        starts = [value for s in sprints if (value := stamp(s["started"])) is not None]
        ends = [value for s in sprints if (value := stamp(s["finished"])) is not None]

        def elapsed_days(starts, ends):
            return max(1, (max(ends) - min(starts)) / 86400) if starts and ends else None

        days = elapsed_days(starts, ends)
        view_roles = []

        def add_supervisor_role(state, now):
            supervisor_status = (
                state.get("status")
                if state.get("status")
                in ("idle", "running", "blocked", "no_work", "paused", "stopped", "interrupted")
                else "unavailable"
            )
            supervisor_active = obj(state.get("active"))
            view_roles.append(
                {
                    "name": "Supervisor",
                    "status": supervisor_status,
                    "assignments": sorted(x for t in active_tasks if (x := identifier(t))),
                    "seconds": elapsed(stamp(supervisor_active.get("started_at")), now)
                    if supervisor_active
                    else None,
                    "last": {
                        "task": identifier(supervisor_active.get("task_id")),
                        "phase": identifier(supervisor_active.get("phase")),
                        "finished": None,
                        "seconds": None,
                    }
                    if supervisor_active
                    else None,
                }
            )
            return supervisor_status

        supervisor_status = add_supervisor_role(state, now)

        def running_phases(contributions):
            return [p for p in contributions if p["active"]]

        def add_role(view_roles, name, running, last):
            view_roles.append(
                {
                    "name": name,
                    "status": "active" if running else "idle" if last else "unobserved",
                    "assignments": list(dict.fromkeys(p["task"] for p in running if p["task"])),
                    "seconds": max((p["seconds"] for p in running if p["seconds"] is not None), default=None),
                    "last": {
                        "task": last["task"],
                        "phase": last["phase"],
                        "finished": last["finished"],
                        "seconds": last["seconds"],
                        "sprint_status": last["sprint_status"],
                        "requested_model": last.get("requested_model"),
                        "reasoning_effort": last.get("reasoning_effort"),
                        "observed_model": last.get("observed_model"),
                    }
                    if last
                    else None,
                }
            )

        for name in ("Coordinator", "Researcher", "Integration engineer", "Break-fix engineer", "Reviewer", "QA tester", "QA oversight"):
            contributions = roles.get(name, [])
            running = running_phases(contributions)
            last = contributions[-1] if contributions else None
            add_role(view_roles, name, running, last)
        # A roadmap is free-form Markdown in the current plan format; only explicit IDs may be linked.
        milestones = []

        def summarize_milestone(reqs, line, task_map, milestones):
            linked = [rid for rid in reqs if re.search(r"(?<![\w:-])" + re.escape(rid) + r"(?![\w:-])", line)]
            task_links = [
                tid for tid in task_map if re.search(r"(?<![\w:-])" + re.escape(tid) + r"(?![\w:-])", line)
            ]
            linked = list(
                dict.fromkeys(
                    linked
                    + [rid for tid in task_links for rid in task_map[tid]["requirements"] if rid in reqs]
                )
            )
            milestones.append(
                {
                    "title": text(line, 700),
                    "requirements": linked,
                    "tasks": task_links,
                    "percent": percentage(
                        sum(reqs[rid]["status"] == "delivered" for rid in linked), len(linked)
                    ),
                    "blocked": any(reqs[rid]["status"] in ("blocked", "regressed") for rid in linked),
                }
            )

        if isinstance(roadmap, str):
            for line in re.split(r"\n|(?<=\s)(?=\d+\.\s)", roadmap)[:60]:
                if not line.strip():
                    continue
                summarize_milestone(reqs, line, task_map, milestones)
        repair_streak = 0
        feature_tasks = set()

        def update_repair_streak(sprint, feature_tasks, repair_streak):
            if (
                sprint["status"] == "accepted"
                and sprint["queue"] == "integration"
                and sprint["task"]
                and sprint["task"] not in feature_tasks
            ):
                feature_tasks.add(sprint["task"])
                repair_streak = 0
            elif sprint["queue"] == "break-fix" and sprint["status"] in ("accepted", "failed", "blocked"):
                repair_streak += 1
            return repair_streak

        for sprint in sprints:
            repair_streak = update_repair_streak(sprint, feature_tasks, repair_streak)

        def has_history(state, ledger, events, tasks, spec):
            return bool(state or ledger or events or tasks or spec)

        has_records = has_history(state, ledger, events, tasks, spec)
        owner_missing = bool(dead_cycles)

        def status_notice(owner_missing, has_records):
            notice = (
                "Recorded active owner is absent. Supervisor reconciliation may be required."
                if owner_missing
                else None
            )
            if not has_records:
                notice = "No project records have been written yet. Metrics will appear when the supervisor records work."
            return notice

        notice = status_notice(owner_missing, has_records)
        import qa_oversight
        change_view = self.change_projection(root, state)
        native_view = self.native_projection(root, config, state)

        def count_passes(assertion_passed, assertion_failed):
            return assertion_passed if assertion_passed or assertion_failed else None

        def count_failures(assertion_passed, assertion_failed):
            return assertion_failed if assertion_passed or assertion_failed else None

        def count_regressions(history_points, seen_delivered, observed_regressions):
            return observed_regressions if history_points and seen_delivered else None

        def aggregate_usage(usage_totals):
            return {k: sum(v) if v else None for k, v in usage_totals.items()}

        def count_repairs(sprints):
            return sum(s["queue"] == "break-fix" and s["status"] == "accepted" for s in sprints)

        view = {"change_qa": change_view, "native_qa": native_view, "independent_qa": qa_oversight.view(state, now),
                "qa_matrix": matrix,
                "available": True, "stale": owner_missing, "observed_at": iso(now), "notice": notice,
                "project": text(config.get("objective"), 160) or "Supervisor project", "status": supervisor_status,
                "control": control.get("signal") if control.get("signal") in ("run", "pause", "stop") else None,
                "checkpoint": identifier(current.get("candidate_id")), "reconciliation_required": state.get("reconciliation_required") is True,
                "has_records": has_records, "history_truncated": len(sprints) > HISTORY_LIMIT,
                "metric_windows": {"test_rate": "latest 200 cycles, command runs",
                                   "candidate_regressions": "latest 200 cycles",
                                   "first_pass_rate": "latest 200 cycles, task revisions",
                                   "retry_rate": "latest 200 cycles, task revisions, behavioral outcomes",
                                   "acceptance_rate": "latest 200 cycles, task revisions, behavioral outcomes",
                                   "assertions": "latest 200 cycles, reported protected assertions",
                                   "resources": "all recorded cycles with resource evidence",
                                   "other_totals": "all recorded cycles"},
                "metrics": {"completion": percentage(counts["delivered"], total), "requirements": total,
                            "delivered": counts["delivered"], "pending": max(0, total - counts["delivered"] - counts["blocked"] - counts["regressed"]),
                            "blocked": counts["blocked"], "regressed": counts["regressed"], "active_assignments": len(active_tasks),
                            "tasks": len(task_map), "completed_tasks": accepted_count, "remaining_tasks": len(task_map) - accepted_count,
                            "sprint": number(state.get("cycle")), "completed_sprints": outcomes["accepted"] + outcomes["failed"] + outcomes["blocked"],
                            "accepted_sprints": outcomes["accepted"], "rejected_sprints": outcomes["failed"] + outcomes["blocked"],
                            "integration": queue_totals["integration"], "break_fix": queue_totals["break-fix"],
                            "test_rate": percentage(test_passed, test_passed + test_failed), "test_passed": test_passed, "test_failed": test_failed,
                            "checks_passed": checks_passed, "checks_failed": checks_failed,
                            "assertions_passed": count_passes(assertion_passed, assertion_failed),
                            "assertions_failed": count_failures(assertion_passed, assertion_failed),
                            "resources": dict(resources), "rejection_classes": dict(classifications),
                            "candidate_regressions": count_regressions(history_points, seen_delivered, observed_regressions),
                            "velocity": round(len(finished_tasks) / days, 2) if days else None,
                            "operating_seconds": union_time(intervals), "model_calls": model_calls if events else None,
                            "tokens": aggregate_usage(usage_totals),
                            "first_pass_rate": percentage(first_pass, len(finished_tasks)), "retry_rate": percentage(retried, len(attempts)),
                            "acceptance_rate": percentage(len(finished_tasks), len(attempts)),
                            "cycle_acceptance_rate": percentage(outcomes["accepted"], outcomes["accepted"] + outcomes["failed"] + outcomes["blocked"]),
                            "repairs_accepted": count_repairs(sprints),
                            "repair_streak": repair_streak},
                "requirements": list(reqs.values()), "tasks": list(task_map.values()), "milestones": milestones,
                "sprints": list(reversed(recent)), "roles": view_roles, "history": history_points, "evidence": evidence}
        metrics = view["metrics"]
        cohorts = {}

        def add_cost(cost, cohort):
            if cost is None:
                cohort["unknown_cost"] += 1
            else:
                cohort["known_cost"] += 1
                cohort["cost_usd"] = (cohort["cost_usd"] or 0) + cost

        def track_missing_usage(call, cohort):
            if any(v is None for v in call["usage"].values()):
                cohort["unknown_usage"] += 1


        def summarize_engines(sprints, cohorts, view):
            for sprint in sprints:
                for call in sprint.get("invocations", []):
                    key = tuple(call[k] for k in ("engine", "provider", "model", "role"))
                    cohort = cohorts.setdefault(
                        key,
                        {
                            "calls": 0,
                            "known_cost": 0,
                            "unknown_cost": 0,
                            "cost_usd": None,
                            "usage": {},
                            "unknown_usage": 0,
                        },
                    )
                    cohort["calls"] += 1
                    cost = call["cost"]
                    add_cost(cost, cohort)
                    track_missing_usage(call, cohort)
                    for field, value in call["usage"].items():
                        if value is not None:
                            cohort["usage"][field] = cohort["usage"].get(field, 0) + value
            view["engine_metrics"] = [
                dict(zip(("engine", "provider", "model", "role"), key), **value)
                for key, value in sorted(cohorts.items())
            ]
            view["cohort_scope"] = "Recorded finished invocations across retained lifecycle history"

        summarize_engines(sprints, cohorts, view)
        from kpi_projection import project as project_kpis
        contract = {"plan": plan, "sha256": binding.get("sha256")} if plan else None
        self.kpi_inputs = (sprints, list(reqs.values()), list(task_map.values()), evidence, state, now, matrix, contract)
        view["kpis"] = project_kpis(sprints, list(reqs.values()), list(task_map.values()), evidence,
                                    state=state, now=now, matrix=matrix, contract=contract)

        def finalize_metrics(state, metrics, events, evidence, has_records):
            if not state:
                metrics["active_assignments"] = None
            if not state and not events:
                for key in (
                    "completed_sprints",
                    "accepted_sprints",
                    "rejected_sprints",
                    "integration",
                    "break_fix",
                    "repairs_accepted",
                    "repair_streak",
                ):
                    metrics[key] = None
            if not any(item["checks"] for item in evidence.values()):
                for key in ("checks_passed", "checks_failed", "test_passed", "test_failed"):
                    metrics[key] = None
            if not has_records:
                for key in (
                    "requirements",
                    "delivered",
                    "pending",
                    "blocked",
                    "regressed",
                    "tasks",
                    "completed_tasks",
                    "remaining_tasks",
                ):
                    metrics[key] = None

        finalize_metrics(state, metrics, events, evidence, has_records)
        self.history_pages = [{"id": s["id"], "task": s["task"], "status": s["status"],
                               "started": s["started"], "finished": s["finished"],
                               "seconds": s["seconds"], "model_calls": s["model_calls"]}
                              for s in reversed(sprints)]
        view["history"] = history_points[-HISTORY_LIMIT:]
        return view

    def evidence_for(self, aid):
        view = self.snapshot()
        if aid in view.get("evidence", {}):
            return view["evidence"][aid]
        with self.lock:
            if not self.history_root or aid not in {s["id"] for s in self.history_pages}:
                return None
            root = self.history_root
            state = self.state_file(root, "state.json", limit=None) or {}
            decision = next((d for d in state.get("decisions", []) if d.get("cycle_id") == aid), {})
            validation = obj(decision.get("validation"))
            def verified(name, expected):
                path = root / "runs" / aid / "evidence" / name
                if not expected or path.resolve() != path or not path.is_file() or path.stat().st_size > FILE_LIMIT:
                    return {}
                raw = path.read_bytes()
                return obj(json.loads(raw)) if hashlib.sha256(raw).hexdigest() == expected else {}
            qa = verified("qa-decision.json", obj(validation.get("independent_qa")).get("sha256"))
            criteria = criterion_projection(qa)
            checks, _, _ = command_evidence(verified, aid, validation, detailed=False)
            if not qa and not checks:
                return None
            return {"id": aid, "qa": qa_status(qa),
                    "criteria": criteria[:200], "checks": checks[:200], "delivery": decision.get("outcome") == "accepted",
                    "result_recorded": bool(decision), "truncated": len(criteria) > 200 or len(checks) > 200}

    def history_page(self, offset, limit):
        self.snapshot()
        with self.lock:
            return {"offset": offset, "total": len(self.history_pages),
                    "items": self.history_pages[offset:offset + limit]}

    def kpi_page(self, since=None, until=None, dimensions=None, scope=None):
        self.snapshot()
        with self.lock:
            if self.kpi_inputs is None:
                return {"version": 1, "metrics": [], "series": [], "invocations": [],
                        "limitations": ["No consistent project records are available"]}
            attempts, requirements, tasks, evidence, state, now, matrix, contract = self.kpi_inputs
            from kpi_projection import project
            return project(attempts, requirements, tasks, evidence, state=state, now=now, since=since, until=until,
                           matrix=matrix, dimensions=dimensions, scope=scope, contract=contract)
