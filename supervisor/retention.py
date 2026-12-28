"""Opt-in cleanup of supervisor-owned disposable workspaces."""
import json
from pathlib import Path
import re
import shutil

import governance as gov
from inventory import verify_plain_tree

CYCLE = re.compile(r"cycle-\d{6,}-[a-f0-9]{8}\Z")
SCRATCH = re.compile(r"project-worker-[a-z0-9_-]+\Z")


def retain_rejection(rejection):
    # Retention is conservative; only staged_candidate validates eligibility to
    # restore engineering. Also retain a pre-execution check failure's stage
    # so a reviewed pinned-resource recovery can establish its provenance.
    from staged_candidate import qa_recoverable, SELECTION_FAILURE
    reason = rejection.get("reason", "")
    return (rejection.get("classification") == "staged" or qa_recoverable(reason)
            or (reason == SELECTION_FAILURE and rejection.get("staged_candidate_sha256"))
            or (reason == "Isolated check infrastructure failed; inspect check evidence"
                and rejection.get("staged_candidate_sha256"))
            or reason in ("Required guest observations did not pass", "Required native verification did not pass")
            or reason.startswith(("Live guest readiness probe failed:", "Guest provider registration unavailable:",
                                  "Acceptance prerequisites remain:")))


def referenced_cycles(cycles, state):
    referenced = {t["lineage"]["parent_cycle"] for t in state.get("routed_tasks", {}).values() if t.get("lineage")}
    links = {}
    for cycle in cycles.values():
        for name in ("guest-retry.json", "staged-reuse.json"):
            path = cycle / name
            if not path.is_file():
                continue
            try:
                previous = json.loads(path.read_text(encoding="utf-8"))["previous_cycle"]
                if CYCLE.fullmatch(previous):
                    links.setdefault(cycle.name, []).append(previous)
                    if name == "staged-reuse.json":
                        referenced.add(previous)
            except (OSError, ValueError, KeyError, TypeError):
                referenced.add(cycle.name)
    referenced.update(r["cycle_id"] for r in state.get("rejections", [])
                      if retain_rejection(r) and CYCLE.fullmatch(r.get("cycle_id", "")))
    checkpoint = state.get("checkpoint")
    latest = max((d["cycle_id"] for d in state.get("decisions", []) if checkpoint and d.get("outcome") == "accepted"
                  and d.get("checkpoint") == checkpoint and d.get("cycle_id")), default=None)
    if latest:
        referenced.add(latest)
    # Follow complete recorded ancestry once, including mixed staged and guest
    # retry chains. A referenced candidate is never part of the deletion quota.
    pending = list(referenced)
    while pending:
        for previous in links.get(pending.pop(), []):
            if previous not in referenced:
                referenced.add(previous)
                pending.append(previous)
    return referenced


def disposable_paths(cycle):
    evidence = cycle / "evidence"
    paths = [cycle / "stage"]
    if evidence.is_dir() and evidence.resolve() == evidence:
        paths.extend(path for path in evidence.iterdir() if SCRATCH.fullmatch(path.name))
    return paths


def disposable_measure(target, *, scratch):
    from project_scratch import has_transfers
    if not target.is_dir() or target.is_symlink() or target.resolve() != target:
        return None
    try:
        measured = verify_plain_tree(target)
        return None if scratch and has_transfers(target) else measured
    except (OSError, ValueError):
        return None


def _validate_limits(keep, max_bytes):
    if type(keep) is not int or keep < 0:
        raise ValueError("disposable_stage_retention must be a nonnegative integer")
    if type(max_bytes) is not int or max_bytes < 0:
        raise ValueError("Disposable workspace quota must be a nonnegative integer")


def _active_work(state):
    return state.get("active") or state.get("engineering_claims") or state.get("reconciliation_required")


def _index_cycles(runs):
    return {
        p.name: p
        for p in runs.iterdir()
        if CYCLE.fullmatch(p.name) and p.is_dir() and not p.is_symlink() and p.resolve() == p
    }


def _preserve_cycle(name, referenced, cycle):
    return name in referenced or (cycle / "proposal.json").exists() or (cycle / "reproduction.json").exists()


def prune(root, state, keep=2, max_bytes=2 * 1024**3, config=None):
    _validate_limits(keep, max_bytes)
    if _active_work(state):
        return []
    root = Path(root).resolve(strict=True)
    runs = root / "runs"
    if not runs.exists():
        return []
    if runs.resolve(strict=True) != runs:
        raise ValueError("Invalid runs directory")
    cycles = _index_cycles(runs)
    referenced = referenced_cycles(cycles, state)
    # Keep all proposal and reproduction cycles, including historical evidence.
    from isolated_worker import pending
    import project_scratch
    candidates = []
    for name, cycle in cycles.items():
        if _preserve_cycle(name, referenced, cycle):
            continue
        try:
            result = json.loads((cycle / "result.json").read_text(encoding="utf-8"))
            journal = cycle / "promotion.json"
            if result.get("outcome") == "accepted":
                if not journal.is_file() or json.loads(journal.read_text(encoding="utf-8")).get("status") != "committed":
                    continue
            elif result.get("outcome") != "rejected" or journal.exists():
                continue
            if not pending(cycle):
                candidates.append(cycle)
        except (OSError, ValueError, TypeError):
            continue

    def external_journals(cycle):
        return sorted((cycle / "evidence" / "scratch-ownership").glob("*.json")) if config else []

    def disposable_size(cycle):
        total = sum(measure[1] for target in disposable_paths(cycle)
                    if (measure := disposable_measure(target, scratch=target.name != "stage")))
        for journal in external_journals(cycle):
            try:
                path, record = project_scratch.owned(journal, config, cycle / "evidence")
                if record["state"] != "removed":
                    measure = disposable_measure(path, scratch=True)
                    total += measure[1] if measure else 0
            except (OSError, ValueError, KeyError):
                continue
        return total

    ordered = sorted(candidates, reverse=True)
    sizes = {cycle: disposable_size(cycle) for cycle in ordered}
    total = sum(sizes[c] for c in ordered[:keep])
    remove = set(ordered[keep:])
    for cycle in reversed(ordered[:keep]):
        if total <= max_bytes:
            break
        remove.add(cycle)
        total -= sizes[cycle]
    removed = []
    for cycle in sorted(remove):
        evidence = cycle / "evidence"
        for journal in external_journals(cycle):
            try:
                project_scratch.dispose(journal, config, evidence)
            except (OSError, ValueError, KeyError):
                # Unknown ownership remains protected for operator reconciliation.
                continue
        for target in disposable_paths(cycle):
            measured = disposable_measure(target, scratch=target.name != "stage")
            if measured is None:
                continue
            if target.parent not in (cycle, evidence) or cycle.resolve().parent != runs:
                raise ValueError("Disposable workspace escaped its owned directory")
            files, size = measured
            audit = cycle / ("retention-" + target.name + ".json")
            record = {"version": 1, "path": str(target.relative_to(cycle)), "files": files, "bytes": size}
            gov.atomic(audit, dict(record, status="deleting", at=gov.utc()))
            try:
                shutil.rmtree(target)
            except OSError as exc:
                gov.atomic(audit, dict(record, status="incomplete", error=str(exc), at=gov.utc()))
                continue
            gov.atomic(audit, dict(record, status="removed", at=gov.utc()))
            removed.append(str(target.relative_to(runs)))
    return removed
