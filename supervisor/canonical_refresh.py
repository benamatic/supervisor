"""Refresh stale baseline defects using the ordinary failed-check reproduction."""
from pathlib import Path

import routed


def refresh(a, cfg, state, root, base, stop):
    statuses = state.get("routed_task_status", {})
    repairs = state.get("routed_tasks", {})
    pending = [(tid, status) for tid, status in statuses.items()
               if status.get("status") == "needs_reproduction" and status.get("retries", 0) < 3
               and not repairs[tid].get("qa_finding_id")]
    if not pending:
        return False

    import adapter
    source = adapter if cfg.get("adapter_module") == "github_issues" else a.adapter_for(cfg)
    tasks = {t["id"]: t for t in source.make_packet(cfg, state)["ready_tasks"]}
    for tid, status in pending:
        repair = repairs[tid]
        origin = repair["origin"]
        parent = tasks.get(origin.get("parent_task")) or repairs.get(origin.get("parent_task"))
        if (not parent or (origin.get("parent_signature") and origin["parent_signature"] != a.task_signature(parent))
                or not routed.within_scope(a, repair["scope"], parent["scope"])):
            status.update(status="superseded", reason="Parent contract removed or scope changed")
            continue
        try:
            checks = origin.get("failed_check")
            if not checks:
                # Older opaque-command discoveries stored just their citations.
                evidence = origin.get("evidence_sha256", {})
                if not evidence or any(a.sha_file(Path(path)) != digest for path, digest in evidence.items()):
                    raise ValueError("Previous defect evidence is unavailable; independent review is required")
                previous = Path(next(iter(evidence))).resolve().parent.parent
                if previous.parent != (root / "runs").resolve():
                    raise ValueError("Previous reproduction is outside the run directory")
                checks = routed.canonical_check_identity(a, previous, {"evidence": list(evidence)})
            ledger, _ = routed.requirements(cfg, root, parent, current=a.identity(base), persist=False)
            required = routed.applicable(ledger, set(routed.requirement_ids(parent)) | set(routed.requirement_ids(repair)))
            cycle, failed = routed.reproduce_checks(a, cfg, state, root, base, parent, checks, required, stop,
                                                   {"previous_repair": tid})
            evidence = [path for observed, path in failed
                        if any(routed.same_failed_check(check, observed) for check in checks)]
            if evidence:
                finding = {"summary": repair["summary"], "scope": repair["scope"],
                           "criteria": repair.get("repair_observations", repair["criteria"]),
                           "requirement_ids": routed.requirement_ids(repair), "evidence": evidence}
                routed.admit_canonical(a, root, state, parent, finding, base, cycle, cfg=cfg)
            status.update(status="superseded", reason="Fresh reproduction completed", reproduction=cycle.name)
        except (OSError, ValueError, a.Rejected) as exc:
            status.update(reason=str(exc), retries=status.get("retries", 0) + 1)
    a.write_json(root / "state.json", state)
    return True
