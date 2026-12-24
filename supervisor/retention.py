"""Opt-in cleanup of supervisor-owned disposable workspaces."""
import json
from pathlib import Path
import re
import shutil

import governance as gov
from inventory import verify_plain_tree

CYCLE = re.compile(r"cycle-\d{6,}-[a-f0-9]{8}\Z")
SCRATCH = re.compile(r"project-worker-[a-z0-9_-]+\Z")


def prune(root, state, keep):
    if type(keep) is not int or keep < 0:
        raise ValueError("disposable_stage_retention must be a nonnegative integer")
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
    checkpoint = state.get("checkpoint")
    current_cycles = [d["cycle_id"] for d in state.get("decisions", [])
                      if checkpoint and d.get("outcome") == "accepted"
                      and d.get("checkpoint") == checkpoint and d.get("cycle_id")]
    if current_cycles:
        referenced.add(max(current_cycles))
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
    for cycle in sorted(candidates, reverse=True)[keep:]:
        evidence = cycle / "evidence"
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
