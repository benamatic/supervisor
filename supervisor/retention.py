"""Opt-in cleanup of supervisor-owned disposable workspaces."""
import json
from pathlib import Path
import re
import shutil

import governance as gov
from inventory import verify_plain_tree

CYCLE = re.compile(r"cycle-\d{6,}-[a-f0-9]{8}\Z")
SCRATCH = re.compile(r"project-worker-[a-z0-9_-]+\Z")


def prune(root, state, keep=2, max_bytes=2 * 1024**3, config=None):
    if type(keep) is not int or keep < 0:
        raise ValueError("disposable_stage_retention must be a nonnegative integer")
    if type(max_bytes) is not int or max_bytes < 0:
        raise ValueError("Disposable workspace quota must be a nonnegative integer")
    if state.get("active") or state.get("engineering_claims") or state.get("reconciliation_required"):
        return []
    root = Path(root).resolve(strict=True)
    if not (root / "runs").exists():
        return []
    runs = (root / "runs").resolve(strict=True)
    if runs != root / "runs":
        raise ValueError("Invalid runs directory")
    referenced = {t["lineage"]["parent_cycle"] for t in state.get("routed_tasks", {}).values()
                  if t.get("lineage")}
    # A rejected candidate can still be the only copy of an accepted engineering
    # proposal waiting for guest infrastructure. Retain its complete retry chain.
    for rejection in state.get("rejections", []):
        reason = rejection.get("reason", "")
        if (rejection.get("classification") == "staged" or
                reason in ("Required guest observations did not pass", "Required native verification did not pass")
                or reason.startswith(("Independent QA observation selection:", "Independent local observation",
                                      "Independent QA evidence insufficient:", "Independent QA sufficiency review differs",
                                      "Missing mapped native evidence:", "QA review interrupted",
                                      "Independent QA reviewer unavailable:", "Independent QA review protocol unavailable:",
                                      "Live guest readiness probe failed:", "Guest provider registration unavailable:",
                                      "Acceptance prerequisites remain:"))):
            cycle_id = rejection.get("cycle_id", "")
            while CYCLE.fullmatch(cycle_id) and cycle_id not in referenced:
                referenced.add(cycle_id)
                retry = runs / cycle_id / "guest-retry.json"
                if not retry.is_file():
                    break
                try:
                    cycle_id = json.loads(retry.read_text(encoding="utf-8"))["previous_cycle"]
                except (OSError, ValueError, KeyError, TypeError):
                    # Preserve the known retry candidate if its lineage needs review.
                    break
    checkpoint = state.get("checkpoint")
    current_cycles = [d["cycle_id"] for d in state.get("decisions", [])
                      if checkpoint and d.get("outcome") == "accepted"
                      and d.get("checkpoint") == checkpoint and d.get("cycle_id")]
    if current_cycles:
        referenced.add(max(current_cycles))
    for cycle in runs.iterdir():
        reuse = cycle / "staged-reuse.json"
        if not CYCLE.fullmatch(cycle.name) or not reuse.is_file():
            continue
        try:
            previous = json.loads(reuse.read_text(encoding="utf-8"))["previous_cycle"]
            if CYCLE.fullmatch(previous):
                referenced.add(previous)
        except (OSError, ValueError, KeyError, TypeError):
            referenced.add(cycle.name)
    # Keep all proposal and reproduction cycles, including historical evidence.
    candidates = []
    for cycle in runs.iterdir():
        if (not CYCLE.fullmatch(cycle.name) or cycle.name in referenced or cycle.is_symlink()
                or cycle.resolve().parent != runs or (cycle / "proposal.json").exists()
                or (cycle / "reproduction.json").exists()):
            continue
        try:
            result = json.loads((cycle / "result.json").read_text(encoding="utf-8"))
            journal = cycle / "promotion.json"
            if result.get("outcome") == "accepted":
                if not journal.is_file() or json.loads(journal.read_text(encoding="utf-8")).get("status") != "committed":
                    continue
            elif result.get("outcome") != "rejected" or journal.exists():
                continue
            from isolated_worker import pending
            if pending(cycle):
                continue
            candidates.append(cycle)
        except (OSError, ValueError, TypeError):
            continue
    removed = []
    def disposable_size(cycle):
        stage = cycle / "stage"
        if not stage.is_dir() or stage.is_symlink():
            return 0
        try:
            verify_plain_tree(stage)
            return sum(p.stat().st_size for p in stage.rglob("*") if p.is_file())
        except (OSError, ValueError):
            return 0

    ordered = sorted(candidates, reverse=True)
    def external_journals(cycle):
        return sorted((cycle / "evidence" / "scratch-ownership").glob("*.json")) if config else []

    def external_size(cycle):
        import project_scratch
        total = 0
        for journal in external_journals(cycle):
            try:
                path, record = project_scratch.owned(journal, config, cycle / "evidence")
                if record["state"] != "removed" and path.exists():
                    verify_plain_tree(path)
                    total += sum(p.stat().st_size for p in path.rglob("*") if p.is_file())
            except (OSError, ValueError, KeyError):
                continue
        return total

    sizes = {cycle: disposable_size(cycle) + external_size(cycle) for cycle in ordered}
    total = sum(sizes.values())
    remove = set(ordered[keep:])
    total -= sum(sizes[c] for c in remove)
    for cycle in reversed(ordered[:keep]):
        if total <= max_bytes:
            break
        remove.add(cycle)
        total -= sizes[cycle]
    for cycle in sorted(remove):
        evidence = cycle / "evidence"
        if config:
            import project_scratch
            for journal in external_journals(cycle):
                try:
                    project_scratch.dispose(journal, config, evidence)
                except (OSError, ValueError, KeyError):
                    # Unknown ownership remains protected for operator reconciliation.
                    continue
        targets = [cycle / "stage"]
        if evidence.is_dir() and evidence.resolve() == evidence:
            for scratch in evidence.iterdir():
                if SCRATCH.fullmatch(scratch.name) and scratch.is_dir():
                    # Artifact transfers can be required for later evidence review.
                    if any(p.is_file() for folder in ("artifact-input", "artifact-output")
                           if (scratch / folder).is_dir() for p in (scratch / folder).rglob("*")):
                        continue
                    targets.append(scratch)
        for target in targets:
            if not target.exists() or target.is_symlink() or target.resolve() != target:
                continue
            if target.parent not in (cycle, evidence) or cycle.resolve().parent != runs:
                raise ValueError("Disposable workspace escaped its owned directory")
            try:
                verify_plain_tree(target)
            except (OSError, ValueError):
                continue
            files = [p for p in target.rglob("*") if p.is_file()]
            size = sum(p.stat().st_size for p in files)
            audit = cycle / ("retention-" + target.name + ".json")
            record = {"version": 1, "path": str(target.relative_to(cycle)),
                      "files": len(files), "bytes": size}
            gov.atomic(audit, dict(record, status="deleting", at=gov.utc()))
            try:
                shutil.rmtree(target)
            except OSError as exc:
                gov.atomic(audit, dict(record, status="incomplete", error=str(exc), at=gov.utc()))
                continue
            gov.atomic(audit, dict(record, status="removed", at=gov.utc()))
            removed.append(str(target.relative_to(runs)))
    return removed
