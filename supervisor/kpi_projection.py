"""Versioned manager measurements over retained, identity-bound observations."""
from collections import defaultdict
from datetime import datetime, timezone
from math import ceil
from pathlib import Path
from contextlib import closing
import json
import sqlite3
from check_measurements import summarize as check_effort

DIMENSIONS = ("role", "engine", "provider", "connection", "model", "settings_revision")


def by_field(rows, field):
    groups = defaultdict(list)
    for row in rows:
        groups[row.get(field)].append(row)
    return groups


def timestamp(value):
    try:
        dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
        return dt.timestamp() if dt.tzinfo else None
    except (AttributeError, TypeError, ValueError, OverflowError):
        return None


def percentage(numerator, denominator):
    return round(100 * numerator / denominator, 1) if denominator else None


def union_time(intervals):
    """Elapsed time covered by any interval, counting overlaps once."""
    if not intervals:
        return None
    ordered = sorted(intervals)
    total = 0
    start, end = ordered[0]
    for left, right in ordered[1:]:
        if left > end:
            total += end - start
            start, end = left, right
        else:
            end = max(end, right)
    return round(total + end - start, 1)

def matches(row, filters):
    return all(row.get(key) == value for key, value in filters.items())


def inside_window(value, lo, hi):
    return isinstance(value, (int, float)) and (lo is None or value >= lo) and (hi is None or value < hi)


def measurement_coverage(known, total):
    return "complete" if known == total else "partial"


def approved_coverage(contract, matrix, requirements):
    """Count original supplied matrix IDs once, with every approved platform obligation."""
    if not contract:
        return None
    plan = contract["plan"]
    definitions = plan.get("requirements", [])
    provenance = plan.get("adoption", {}).get("requirements", {})
    originals = {r["id"] for r in definitions if not r.get("platform_origin") and not r.get("derived_from")
                 and provenance.get(r["id"], {}).get("kind") == "confirmed"
                 and "client-acceptance-matrix" in provenance.get(r["id"], {}).get("refs", [])}
    expected = defaultdict(set)
    verified = {(r["criterion"], r["platform"]) for r in matrix if r["status"] == "verified"}
    for definition in definitions:
        rid = definition["id"]
        origin = definition.get("platform_origin", rid)
        if origin not in originals:
            continue
        platforms = set(plan.get("live_requirements", {}).get(rid, []))
        platforms.update(definition.get("native_platforms", []))
        if rid in plan.get("guest_acceptance", {}):
            platforms.add(plan["guest_acceptance"][rid])
        expected[origin].update((rid, platform) for platform in (platforms or {"host"}))
    delivered = {r["id"] for r in requirements if r.get("status") == "delivered"}
    engineering = {r["id"] for r in definitions if r.get("derived_from")}
    return {"plan_sha256": contract.get("sha256"),
            "originals": [{"id": rid, "verified": pairs <= verified,
                           "obligations": [{"criterion": key, "platform": platform,
                                            "verified": (key, platform) in verified}
                                           for key, platform in sorted(pairs)]}
                          for rid, pairs in sorted(expected.items())],
            "derived_engineering": {"verified": sorted(engineering & delivered), "total": sorted(engineering)}}


def with_scorecard(view):
    """Group the existing measurement rows without recounting work or inventing data."""
    categories = (
        ("code_quality", "Code quality and maintainability", ("findings_critical", "findings_high"),
         ("static_complexity", "duplication", "coupling", "churn")),
        ("execution_efficiency", "Execution efficiency", ("operational_wall", "worker_effort", "assignment_wait",
          "invocations", "input_tokens", "output_tokens", "cached_input_tokens", "native_acquired", "vm_memory"),
         ("owned_cpu_peak", "owned_memory_peak", "bytes_hashed_or_copied", "scratch_peak")),
        ("qa_efficiency", "Independent QA efficiency and quality", ("criterion_coverage", "matrix_platform_coverage",
          "command_pass", "fresh_check_receipts", "retained_check_receipts", "check_seconds", "retained_check_seconds",
          "host_batch_seconds", "native_completed_observations"),
         ("eligible_reuse_denominator", "equivalent_repeat_work", "adjudicated_false_rejections")),
        ("autonomous_reliability", "Autonomous execution reliability", ("matrix_original_coverage", "derived_engineering_coverage",
          "requirement_coverage", "verified_deliveries", "first_pass", "retry_rate", "interruptions", "linked_rework", "oldest_work"),
         ("operator_follow_up_time", "eligible_automatic_recovery_rate", "release_ready_milestones")),
    )
    metrics = {m["id"]: m for m in view.get("metrics", [])}
    view["scorecard"] = {"version": 1, "identity": view.get("identity"), "window": view.get("window"),
                         "dimensions": view.get("dimensions", {}), "scope_filters": view.get("scope_filters", {}),
                         "categories": [{"id": key, "label": label,
                                         "metrics": [metrics[mid] for mid in mids if mid in metrics],
                                         "unavailable": [*missing, *(mid for mid in mids if mid not in metrics)]}
                                        for key, label, mids, missing in categories]}
    return view


def validate_filters(values, allowed, kind):
    if set(values) - allowed or any(not isinstance(v, str) or not 1 <= len(v) <= 161 for v in values.values()):
        raise ValueError("Invalid KPI " + kind)


def invocation_metrics(selected, dimensions, metric, rate):
    """Project recorded invocation cohorts and their resource measurements."""
    calls = [c for a in selected for c in a.get("invocations", [])
             if all((c.get(k) or "unknown") == v for k, v in dimensions.items())]
    known = [c for c in calls if c.get("cost") is not None]
    metric("cost", "Recorded cost", "Resources", "USD", sum(c["cost"] for c in known) if known else None,
           len(known), len(calls), len(calls), [c["attempt"] for c in known],
           quality=measurement_coverage(len(known), len(calls)))
    rate("cost_coverage", "Cost coverage", "Resources", len(known), len(calls))
    for field in ("input_tokens", "output_tokens", "cached_input_tokens"):
        observed = [(value, c["attempt"]) for c in calls if (value := c.get("usage", {}).get(field)) is not None]
        metric(field, field.replace("_", " ").title(), "Resources", "tokens",
               sum(v for v, _ in observed) if observed else None, len(observed), len(calls), len(calls),
               [aid for _, aid in observed], quality=measurement_coverage(len(observed), len(calls)))
    cohort_rows = invocation_cohorts(calls)
    metric("invocations", "Recorded model invocations", "Resources", "calls", len(calls),
           len(calls), len(calls), len(calls), [c["attempt"] for c in calls])
    starts = [a for a in selected if isinstance(a.get("model_calls"), int)]
    metric("model_starts", "Recorded model starts", "Resources", "calls",
           sum(a["model_calls"] for a in starts) if starts and not dimensions else None,
           len(starts), len(selected), len(starts), [a["id"] for a in starts],
           measurement_coverage(len(starts), len(selected)))
    return cohort_rows


def invocation_cohorts(calls):
    """Group measured calls by their complete execution identity."""
    cohorts = defaultdict(list)
    for call in calls:
        key = tuple(call.get(k) or "unknown" for k in DIMENSIONS)
        cohorts[key].append(call)
    cohort_rows = []
    for key, rows in sorted(cohorts.items()):
        known_costs = [r["cost"] for r in rows if r.get("cost") is not None]
        cohort_rows.append(dict(zip(DIMENSIONS, key), calls=len(rows),
                                known_cost=len(known_costs), cost_usd=sum(known_costs) if known_costs else None,
                                known_usage={k: sum(r.get("usage", {}).get(k) is not None for r in rows)
                                             for k in ("input_tokens", "output_tokens", "cached_input_tokens")},
                                records=list(dict.fromkeys(r["attempt"] for r in rows))[:100]))
    return cohort_rows


def queue_wait_metrics(tasks, state, scope, dimensions, lo, hi, metric):
    """Clip recorded queue waits to the requested window and scope."""
    waits = state.get("queue_waits") or {}
    intervals = defaultdict(list)
    task_ids = {t["id"] for t in tasks}
    for row in waits.get("closed", []):
        if ("task" in scope and row.get("task") != scope["task"] or
            "queue" in scope and row.get("task") not in task_ids or
            "attempt" in scope or "outcome" in scope or dimensions):
            continue
        start, end = timestamp(row.get("started")), timestamp(row.get("ended"))
        if start is None or end is None or end < start:
            continue
        left, right = max(start, lo) if lo is not None else start, min(end, hi) if hi is not None else end
        if right >= left:
            intervals[row.get("cause") or "unclassified"].append((right-left, row["task"]))
    for cause, rows in sorted(intervals.items()):
        metric("queue_" + cause, "Observed blocker wait · " + cause, "Flow", "seconds",
               round(sum(v for v, _ in rows), 1), samples=len(rows),
               records=[task for _, task in rows], quality="partial")


def timing_metrics(selected, tasks, state, scope, dimensions, lo, hi, metric):
    """Project observed work intervals and recorded blocker waits."""
    worker = [(timestamp(a.get("started")), timestamp(a.get("finished")), a["id"]) for a in selected]
    intervals = sorted((s, e) for s, e, _ in worker if s is not None and e is not None and e >= s)
    interval_ids = [aid for _, _, aid in worker]
    quality = measurement_coverage(len(intervals), len(worker))
    metric("operational_wall", "Observed operational wall time", "Resources", "seconds",
           union_time(intervals), samples=len(intervals),
           records=interval_ids, quality=quality)
    metric("worker_effort", "Aggregate attempt effort", "Resources", "seconds",
           round(sum(e-s for s, e in intervals), 1) if intervals else None, samples=len(intervals),
           records=interval_ids, quality=quality)
    causes = defaultdict(list)
    for a in selected:
        for wait in a.get("waits", []):
            if isinstance(wait.get("seconds"), (int, float)) and wait["seconds"] >= 0:
                causes[wait.get("cause") or "unknown"].append((wait["seconds"], a["id"]))
    for cause, rows in sorted(causes.items()):
        metric("wait_" + cause, "Wait · " + cause, "Flow", "seconds", round(sum(v for v, _ in rows), 1),
               samples=len(rows), records=[aid for _, aid in rows])
    queue_wait_metrics(tasks, state, scope, dimensions, lo, hi, metric)


def _record_attempt(attempt, groups, key, selected_ids):
    started = timestamp(attempt.get("started")) or 0
    group = groups.setdefault(key, {"first": None, "accepted": None, "count": 0, "selected": False})
    group["count"] += 1
    group["selected"] |= attempt["id"] in selected_ids
    if group["first"] is None or started < group["first"][0]:
        group["first"] = (started, attempt)
    if attempt["status"] == "accepted" and (group["accepted"] is None or started < group["accepted"][0]):
        group["accepted"] = (started, attempt)
    return group


def _report_percentiles(durations, metric):
    for key, label, fraction in (
        ("cycle_median", "Median cycle time", 0.5),
        ("cycle_p90", "P90 cycle time", 0.9),
    ):
        n = len(durations)
        value = (
            round((durations[(n - 1) // 2][0] + durations[n // 2][0]) / 2, 1)
            if fraction == 0.5 and n
            else round(durations[ceil(n * fraction) - 1][0], 1)
            if n >= 10
            else None
        )
        metric(
            key,
            label,
            "Flow",
            "seconds",
            value,
            samples=n,
            records=[a for _, a in durations],
            quality="observed" if n else "unavailable",
        )


def _measure_repairs(metric, behavioral, selected, accepted, attempts):
    metric(
        "interruptions",
        "System and cancelled outcomes",
        "Quality",
        "attempts",
        len(behavioral),
        len(behavioral),
        len(selected),
        len(selected),
        [a["id"] for a in behavioral],
    )
    repairs = [a for a in selected if a.get("queue") == "break-fix" and a.get("id") != a.get("proposal")]
    metric(
        "repair_activity",
        "Break-fix attempts",
        "Quality",
        "attempts",
        len(repairs),
        len(repairs),
        len(selected),
        len(selected),
        [a["id"] for a in repairs],
    )
    changed = {(a.get("task"), a.get("revision")) for a in accepted}
    repaired = {
        (a.get("lineage", {}).get("parent_task"), a.get("lineage", {}).get("parent_signature"))
        for a in attempts
        if a.get("lineage", {}).get("parent_task") and a.get("lineage", {}).get("parent_signature")
    }
    return changed, repaired


def revision_metrics(attempts, selected, selected_ids, metric, rate):
    """Compute behavioral revision, delivery and linked-repair measures."""
    # Keep only the earliest attempt and earliest acceptance for each revision.
    # This preserves historical first-pass semantics without sorting every group.
    groups = {}
    for attempt in attempts:
        key = (attempt.get("task"), attempt.get("revision"))
        if not all(key) or attempt.get("status") not in ("accepted", "failed") or attempt.get("classification") in (
                "infrastructure", "scheduling", "cancelled"):
            continue
        group = _record_attempt(attempt, groups, key, selected_ids)
    accepted, first, retried, eligible = [], [], [], []
    durations = []
    retry_base = 0

    def compare_revision():
        initial = group["first"][1]
        first_accept = group["accepted"][1] if group["accepted"] else None
        if first_accept and first_accept["id"] in selected_ids:
            accepted.append(first_accept)
            start, end = timestamp(initial.get("started")), timestamp(first_accept.get("finished"))
            if start is not None and end is not None and end >= start:
                durations.append((end - start, first_accept["id"]))
        if initial["id"] in selected_ids:
            eligible.append(initial)
            if initial["status"] == "accepted":
                first.append(initial)
        if group["count"] > 1:
            retried.append(initial)

    for group in groups.values():
        if not group["selected"]:
            continue
        retry_base += 1
        compare_revision()
    metric("throughput", "Accepted task revisions", "Flow", "revisions", len(accepted),
           len(accepted), None, len(accepted), [a["id"] for a in accepted])
    deliveries = {}
    for a in sorted((a for a in attempts if a.get("status") == "accepted"),
                    key=lambda x: timestamp(x.get("finished")) or float("inf")):
        for rid in a.get("verified_requirements", []):
            deliveries.setdefault(rid, a)
    delivered_in_window = {rid: a for rid, a in deliveries.items() if a["id"] in selected_ids}
    metric("verified_deliveries", "Recorded first requirement deliveries", "Flow", "requirements",
           len(delivered_in_window), len(delivered_in_window), None, len(delivered_in_window),
           [a["id"] for a in delivered_in_window.values()], "partial")
    rate("first_pass", "First attempt acceptance", "Quality", len(first), len(eligible), [a["id"] for a in eligible])
    rate("retry_rate", "Behavioral retry rate", "Quality", len(retried), retry_base, [a["id"] for a in retried])
    durations.sort()
    _report_percentiles(durations, metric)
    behavioral = [a for a in selected if a.get("classification") in ("infrastructure", "scheduling", "cancelled")]
    changed, repaired = _measure_repairs(metric, behavioral, selected, accepted, attempts)
    rate("linked_rework", "Accepted revisions with linked repair", "Quality",
         len(changed & repaired), len(changed), [a["id"] for a in accepted
                                                if (a.get("task"), a.get("revision")) in repaired],
         "partial")


def _build_task_filter(scope):
    return {key: scope[key] for key in ("task", "queue") if key in scope}


def _scope_tasks(task_filter, requirements, tasks):
    task_scope = {"id" if key == "task" else key: value for key, value in task_filter.items()}
    tasks = [t for t in tasks if matches(t, task_scope)]
    ids = {rid for t in tasks for rid in t.get("requirements", [])}
    requirements = [r for r in requirements if r["id"] in ids]
    return task_scope, ids, requirements, tasks


def _filter_matrix(matrix, ids):
    return [r for r in matrix if r["criterion"] in ids]


def _filter_attempts(attempts, task_filter):
    return [a for a in attempts if matches(a, task_filter)]


def _validate_time_window(since, lo, until, hi, scope):
    if (since and lo is None) or (until and hi is None) or (lo is not None and hi is not None and lo >= hi):
        raise ValueError("Invalid UTC time window")
    return {
        field: scope[key] for key, field in (("attempt", "id"), ("outcome", "status")) if key in scope
    }


def _select_attempts(attempts, terminal_filter, lo, hi):
    return [
        a
        for a in attempts
        if matches(a, terminal_filter) and inside_window(timestamp(a.get("finished")), lo, hi)
    ]


def _active_requirements(requirements, rate):
    active = [r for r in requirements if r.get("status") != "superseded"]
    delivered = [r for r in active if r.get("status") == "delivered"]
    rate(
        "requirement_coverage",
        "Verified requirements",
        "Scope",
        len(delivered),
        len(active),
        [r["id"] for r in delivered],
    )
    return active


def _add_approval(approval, rate):
    if approval is not None:
        originals = approval["originals"]
        obligations = [ob for row in originals for ob in row["obligations"] if ob["platform"] != "host"]
        rate(
            "matrix_original_coverage",
            "Original matrix IDs fully verified",
            "Scope",
            sum(r["verified"] for r in originals),
            len(originals),
            [r["id"] for r in originals],
        )
        rate(
            "matrix_platform_coverage",
            "Original matrix platform obligations verified",
            "Scope",
            sum(r["verified"] for r in obligations),
            len(obligations),
            [r["criterion"] for r in obligations],
        )
        derived = approval["derived_engineering"]
        rate(
            "derived_engineering_coverage",
            "Derived engineering requirements delivered",
            "Scope",
            len(derived["verified"]),
            len(derived["total"]),
            derived["verified"],
        )


def _record_coverage(rate, matrix):
    rate(
        "criterion_coverage",
        "Current criterion coverage",
        "QA",
        sum(r["status"] == "verified" for r in matrix),
        len(matrix),
        [r["criterion"] for r in matrix],
    )


def _record_platform_coverage(rate, platform, subset):
    rate(
        "criterion_" + platform,
        "Current proof · " + platform,
        "QA",
        sum(r["status"] == "verified" for r in subset),
        len(subset),
        [r["criterion"] for r in subset],
    )


def _open_attempts(attempts):
    return [
        a
        for a in attempts
        if not a.get("finished") and a.get("status") in ("assigned", "executing", "validating", "prepared")
    ]


def _report_work_age(metric, ages, selected):
    metric(
        "oldest_work",
        "Oldest active work",
        "Flow",
        "seconds",
        round(max(ages)[0], 1) if ages else None,
        samples=len(ages),
        records=[aid for _, aid in sorted(ages, reverse=True)],
    )
    waits = [
        (a["assignment_wait_seconds"], a["id"])
        for a in selected
        if a.get("assignment_wait_seconds") is not None
    ]
    metric(
        "assignment_wait",
        "Recorded assignment wait",
        "Flow",
        "seconds",
        round(sum(v for v, _ in waits), 1) if waits else None,
        len(waits),
        len(selected),
        len(selected),
        [aid for _, aid in waits],
        measurement_coverage(len(waits), len(selected)),
    )


def _collect_receipts(selected, evidence, rate):
    receipts = [c for a in selected for c in evidence.get(a["id"], {}).get("checks", [])]
    checks = [c for c in receipts if c.get("status") in ("pass", "fail")]
    rate(
        "command_pass",
        "Observed command pass rate",
        "QA",
        sum(c["status"] == "pass" for c in checks),
        len(checks),
        [a["id"] for a in selected if a["id"] in evidence],
        "partial",
    )
    effort = check_effort(
        [{"results": [dict(c, reused_from=c.get("reused_from") or c.get("reused")) for c in receipts]}]
    )
    return receipts, effort


def _has_observations(receipts):
    return any(c.get("worker_record_sha256") or c.get("worker_record") for c in receipts)


def _review_status(oversight, metric, now):
    review = oversight.get("last") or {}
    reviewed_at = timestamp(review.get("at"))
    metric(
        "review_lag",
        "Time since recorded review",
        "QA",
        "seconds",
        round(max(0, now - reviewed_at), 1) if now is not None and reviewed_at is not None else None,
        samples=int(reviewed_at is not None),
    )
    findings = (oversight.get("findings") or {}).values()
    for severity in ("critical", "high", "medium", "low"):
        opened = [f for f in findings if f.get("severity") == severity and f.get("status") == "verified"]
        metric(
            "findings_" + severity,
            "Open verified findings · " + severity,
            "QA",
            "findings",
            len(opened) if oversight else None,
            samples=len(opened),
        )
    return review


def project(attempts, requirements, tasks, evidence, *, state=None, now=None, since=None, until=None, matrix=(), dimensions=None, scope=None, contract=None):
    """Time filters apply to terminal observations. Current scope remains current."""
    state = state or {}
    dimensions = dimensions or {}
    validate_filters(dimensions, set(DIMENSIONS), "dimension")
    scope = scope or {}
    validate_filters(scope, {"task", "queue", "attempt", "outcome"}, "scope")
    approval = approved_coverage(contract, matrix, requirements)
    task_filter = _build_task_filter(scope)
    if task_filter:
        task_scope, ids, requirements, tasks = _scope_tasks(task_filter, requirements, tasks)
        matrix = _filter_matrix(matrix, ids)
        attempts = _filter_attempts(attempts, task_filter)
    lo, hi = timestamp(since), timestamp(until)
    terminal_filter = _validate_time_window(since, lo, until, hi, scope)
    selected = _select_attempts(attempts, terminal_filter, lo, hi)
    selected_ids = {a["id"] for a in selected}
    metrics = []
    def metric(key, label, family, unit, value, numerator=None, denominator=None, samples=0, records=(), quality="observed"):
        metrics.append({"id": key, "label": label, "family": family, "unit": unit, "value": value,
                        "numerator": numerator, "denominator": denominator, "samples": samples,
                        "coverage": quality if value is not None else "unavailable",
                        "records": list(dict.fromkeys(records))[:100], "record_count": len(set(records)),
                        "cohort": "current" if family == "Scope" or key in ("criterion_coverage", "wip", "oldest_work") or key.startswith("tasks_") else "window",
                        "window": {"since": since, "until": until, "end_exclusive": True},
                        "version": 1})
    def rate(key, label, family, good, total, records=(), quality="observed"):
        metric(key, label, family, "%", percentage(good, total),
               good, total, total, records, quality)
    active = _active_requirements(requirements, rate)
    _add_approval(approval, rate)
    task_status = by_field(tasks, "status")
    requirement_status = by_field(requirements, "status")
    for status in ("pending", "in_progress", "blocked", "regressed", "awaiting_verification"):
        subset = task_status[status]
        if subset:
            metric("flow_tasks_" + status, "Task state · " + status.replace("_", " "), "Flow", "tasks",
                   len(subset), len(subset), len(tasks), len(tasks), [t["id"] for t in subset])
    for status in ("planned", "in_progress", "blocked", "regressed", "awaiting_verification", "superseded"):
        rows = requirement_status[status]
        metric("requirements_" + status, status.replace("_", " ").title(), "Scope", "requirements",
               len(rows), len(rows), len(requirements), len(requirements), [r["id"] for r in rows])
    for status in ("pending", "in_progress", "blocked", "delivered"):
        rows = task_status[status]
        metric("tasks_" + status, "Tasks " + status.replace("_", " "), "Flow", "tasks",
               len(rows), len(rows), len(tasks), len(tasks), [t["id"] for t in rows])
    _record_coverage(rate, matrix)
    platforms = defaultdict(list)
    for row in matrix:
        platforms[row.get("platform") or "unknown"].append(row)
    for platform, subset in sorted(platforms.items()):
        _record_platform_coverage(rate, platform, subset)
    scopes = []
    active_index = {r["id"]: (i, r) for i, r in enumerate(active)}

    def include_task(active_index, scopes):
        nonlocal task_scope
        for task in tasks:
            linked = set(task.get("requirements", []))
            task_scope = [r for _, r in sorted(active_index[rid] for rid in linked if rid in active_index)]
            if task_scope:
                scopes.append(
                    {
                        "task": task["id"],
                        "requirements": [r["id"] for r in task_scope],
                        "verified": sum(r.get("status") == "delivered" for r in task_scope),
                        "applicable": len(task_scope),
                    }
                )

    include_task(active_index, scopes)
    open_work = _open_attempts(attempts)
    metric("wip", "Work in progress", "Flow", "attempts", len(open_work),
           len(open_work), len(attempts), len(attempts), [a["id"] for a in open_work])
    ages = [(max(0, now - t), a["id"]) for a in open_work
            if now is not None and (t := timestamp(a.get("started"))) is not None]
    _report_work_age(metric, ages, selected)
    revision_metrics(attempts, selected, selected_ids, metric, rate)
    receipts, effort = _collect_receipts(selected, evidence, rate)
    observed = _has_observations(receipts)

    def record_resource():
        metric(
            key,
            label,
            "Resources",
            unit,
            round(effort[key], 3) if observed else None,
            samples=len(receipts),
            quality="partial" if effort["unknown_check_measurements"] else "observed",
        )

    for key, label, unit in (
            ("check_seconds", "Fresh check effort", "seconds"),
            ("retained_check_seconds", "Retained original check effort", "seconds"),
            ("fresh_check_receipts", "Fresh check receipts", "records"),
            ("retained_check_receipts", "Retained check receipts", "records"),
            ("host_batch_seconds", "Fresh host batch effort", "seconds"),
            ("fresh_host_batches", "Fresh host batches", "records")):
        record_resource()
    cohort_rows = invocation_metrics(selected, dimensions, metric, rate)
    timing_metrics(selected, tasks, state, scope, dimensions, lo, hi, metric)
    series = defaultdict(lambda: {"accepted": 0, "failed": 0, "blocked": 0})
    for a in selected:
        day = datetime.fromtimestamp(timestamp(a["finished"]), timezone.utc).date().isoformat()
        if a["status"] in series[day]:
            series[day][a["status"]] += 1
    oversight = state.get("independent_qa") or {}
    review = _review_status(oversight, metric, now)

    def _project_scorecard():
        return with_scorecard(
            {
                "version": 1,
                "window": {"since": since, "until": until, "timezone": "UTC", "end_exclusive": True},
                "scope": "Current requirements and tasks; retained terminal attempt history for time measures",
                "identity": {
                    "checkpoint": state.get("checkpoint"),
                    "plan_sha256": approval["plan_sha256"] if approval else None,
                },
                "approved_coverage": approval,
                "sample_count": len(selected),
                "retained_attempts": len(attempts),
                "metrics": metrics,
                "dimensions": dimensions,
                "scope_filters": scope,
                "task_scopes": scopes,
                "criteria": [
                    {k: r.get(k) for k in ("criterion", "platform", "status", "candidate", "proofs")}
                    for r in matrix
                ],
                "series": [{"date": d, **v} for d, v in sorted(series.items())],
                "invocations": cohort_rows,
                "review": {"last": review.get("at")},
                "limitations": [
                    "Command evidence may be limited to recent retained detail",
                    "Queue wait, deployment and billing require recorded transitions or receipts",
                    "Original matrix coverage describes the whole approved plan, regardless of task and queue filters",
                ],
            }
        )

    return _project_scorecard()


def native_operations(root, since=None, until=None):
    """Read durable native records without creating a database or probing a host.

    Lease rows identify acquisitions, while attempts identify observations.
    Reused observations do not create a new attempt. Missing tables or old
    records remain unknown rather than being interpreted as zero launches.
    """
    path = (Path(root) / "native-qa" / "native.sqlite").resolve()
    if not path.is_file():
        return None
    lo, hi = timestamp(since), timestamp(until)
    try:
        with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as db:
            leases = list(db.execute("SELECT l.id,t.data FROM leases l LEFT JOIN timings t ON t.lease=l.id"))
            attempts = list(db.execute("SELECT seq,started,finished,evidence FROM attempts"))
        acquired, failed = [], []
        for identity, raw in leases:
            try:
                timing = json.loads(raw) if raw else {}
            except (ValueError, TypeError):
                continue
            # Older timing rows have no timestamp. Never assign them to a window.
            acquired_at = timing.get("acquired_at")
            if not inside_window(acquired_at, lo, hi):
                continue
            if isinstance(timing.get("acquisition_seconds"), (int, float)):
                acquired.append(identity)
            elif (timing.get("readiness") or {}).get("status") == "failed":
                failed.append(identity)
        selected = [(seq, end, evidence) for seq, start, end, evidence in attempts if inside_window(start, lo, hi)]
        started = [str(seq) for seq, _, _ in selected]
        measured = [str(seq) for seq, end, evidence in selected if isinstance(end, (int, float)) and evidence]
        return {"acquired": acquired, "failed_acquisitions": failed,
                "attempts": started, "completed_observations": measured,
                "untimed_leases": sum(not raw or '"acquired_at"' not in raw for _, raw in leases)}
    except (sqlite3.Error, OSError, ValueError):
        return None


def _report_capacity(infra, add):
    cap = infra.get("capacity") or {}
    add(
        "vm_capacity",
        "Charged VM slots",
        "Infrastructure",
        "VMs",
        cap.get("active"),
        cap.get("active"),
        cap.get("max_active"),
    )
    add(
        "vm_memory",
        "Charged VM memory",
        "Infrastructure",
        "MiB",
        cap.get("memory_mb"),
        cap.get("memory_mb"),
        cap.get("max_memory_mb"),
    )
    images = [i for i in infra.get("images", []) if i.get("selected")]
    add(
        "image_roles",
        "Selected image registrations",
        "Infrastructure",
        "images",
        len(images) if infra else None,
        len(images),
        len(images),
        [i["version"] for i in images if i.get("version")],
    )


def operations(view, observation, native=None):
    """Add recorded service and capacity measurements without probing a guest."""
    window = view.get("window") or {}
    lo, hi = timestamp(window.get("since")), timestamp(window.get("until"))
    jobs = [j for j in observation.get("jobs", []) if j.get("operation") in ("submit", "approve", "clarify")
            and inside_window(j.get("created"), lo, hi)]
    by_operation = by_field(jobs, "operation")
    by_status = by_field(jobs, "state")
    complete = by_status["completed"]
    duration = [j["finished"] - j["created"] for j in complete
                if isinstance(j.get("finished"), (int, float)) and j["finished"] >= j["created"]]
    def add(key, label, family, unit, value, n, d, records=(), coverage="observed"):
        view["metrics"].append({"id": key, "label": label, "family": family, "unit": unit, "value": value,
                                "numerator": n, "denominator": d, "samples": d,
                                "coverage": coverage if value is not None else "unavailable",
                                "records": list(records)[:100], "record_count": len(records),
                                "cohort": "service", "window": view.get("window"), "version": 1})
    add("intake_jobs", "Onboarding jobs", "Onboarding", "jobs", len(jobs), len(jobs), len(jobs),
        [j["id"] for j in jobs])
    add("intake_success", "Completed onboarding jobs", "Onboarding", "%", round(100*len(complete)/len(jobs), 1)
        if jobs else None, len(complete), len(jobs), [j["id"] for j in complete])
    add("intake_duration", "Completed job mean duration", "Onboarding", "seconds",
        round(sum(duration)/len(duration), 1) if duration else None, len(duration), len(complete),
        [j["id"] for j in complete], "partial")
    for operation in ("submit", "approve", "clarify"):
        rows = by_operation[operation]
        add("intake_" + operation, operation.title() + " jobs", "Onboarding", "jobs",
            len(rows), len(rows), len(jobs), [j["id"] for j in rows])
    for status in ("starting", "running", "failed", "interrupted"):
        rows = by_status[status]
        add("intake_" + status, "Onboarding " + status, "Onboarding", "jobs",
            len(rows), len(rows), len(jobs), [j["id"] for j in rows])
    observed = observation.get("observed")
    add("service_freshness", "Service observation age", "Service", "seconds",
        round(max(0, __import__("time").time() - observed), 1) if isinstance(observed, (int, float)) else None,
        int(isinstance(observed, (int, float))), 1)
    infra = observation.get("infrastructure") or {}
    _report_capacity(infra, add)
    for key, label in (("acquired", "Native leases acquired"),
                       ("failed_acquisitions", "Native acquisitions failed"),
                       ("attempts", "Native observation attempts"),
                       ("completed_observations", "Native observations with evidence")):
        rows = native.get(key, []) if native is not None else []
        add("native_" + key, label, "Infrastructure", "records",
            len(rows) if native is not None else None, len(rows), len(rows), rows,
            "partial" if native and native.get("untimed_leases") else "observed")
    return with_scorecard(view)

def sprint_v2_metrics(projection):
    """Count the authoritative original sprint and criterion projection once."""
    criteria = projection.get("criterion_projection", [])
    sprints = projection.get("sprints", {})
    delivered = sum(row["ledger"]["status"] in ("passed", "owner_checked") for row in criteria)
    blocked = sum(row["ledger"]["status"] == "blocked" for row in criteria)
    failed = sum(row["ledger"]["status"] == "failed" for row in criteria)
    accepted = sum(row["disposition"] == "accepted" for row in sprints.values())
    usage = projection.get("usage") or {}
    return {
        "completion": percentage(delivered, len(criteria)),
        "requirements": len(criteria), "delivered": delivered, "blocked": blocked,
        "regressed": failed, "pending": len(criteria) - delivered - blocked - failed,
        "active_assignments": int(bool(projection.get("active"))),
        "tasks": len(sprints), "completed_tasks": accepted,
        "remaining_tasks": len(sprints) - accepted, "accepted_sprints": accepted,
        "completed_sprints": accepted, "sprint": projection.get("cycle"),
        "break_fix": sum(row.get("progress", {}).get("break_fix_rounds", 0)
                         for row in sprints.values()),
        "usage": dict(usage.get("totals") or {}),
        "usage_observability": dict(usage.get("observability") or {}),
    }
