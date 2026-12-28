"""Copy a quiescent v1 state to a new directory and add governance metadata."""
import argparse
import hashlib
import json
from pathlib import Path
import shutil

import governance as gov


def sha(path):
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def inventory(root):
    files = {}
    for path in root.rglob("*"):
        if path.is_symlink() or (hasattr(path, "is_junction") and path.is_junction()):
            raise ValueError("State contains a link")
        if path.is_file() and path.relative_to(root).as_posix() != "agency.lock":
            files[path.relative_to(root).as_posix()] = sha(path)
    return files


def check_quiescent(root, include_yield=False):
    import agency
    if not (root / "state.json").is_file():
        raise ValueError("A supervisor state record is required")
    state = agency.read_state(root)
    if state.get("status") == "running" or state.get("active") or state.get("engineering_claims") or state.get("reconciliation_required"):
        raise ValueError("Active or unreconciled state cannot be migrated")
    if state.get("yield_sha256") and not include_yield:
        raise ValueError("Yield receipt requires separate operator authorization")
    if any((root / name).exists() for name in ("yield.json", "yield-receipt.json")) and not include_yield:
        raise ValueError("Yield receipt requires separate operator authorization")
    for path in root.rglob("promotion.json"):
        if json.loads(path.read_text(encoding="utf-8-sig")).get("status") != "committed":
            raise ValueError("Unfinished promotion requires reconciliation")
    for path in root.rglob("ownership.json"):
        if json.loads(path.read_text(encoding="utf-8-sig")).get("state") != "released":
            raise ValueError("Outstanding guest ownership requires reconciliation")
    for path in root.rglob("worker-boundaries/*.json"):
        if json.loads(path.read_text(encoding="utf-8-sig")).get("state") != "released":
            raise ValueError("Outstanding worker boundary requires reconciliation")
    return state


def _prepare_migration(source, destination, reset_yield):
    if source == destination or source.is_relative_to(destination) or destination.is_relative_to(source):
        raise ValueError("Migration source and destination must be separate")
    state = check_quiescent(source, include_yield=reset_yield)
    files = inventory(source)
    if any(
        name in files
        for name in (
            "migration-plan.json",
            "migration.json",
            "lifecycle.jsonl",
            gov.DATABASE,
            "migration-original-state.json",
            "migration-original-control.json",
        )
    ):
        raise ValueError("Source already contains governance records")
    excluded = sorted(
        name
        for name, value in files.items()
        if reset_yield
        and (name in ("yield.json", "yield-receipt.json") or value == state.get("yield_sha256"))
    )
    return state, files, excluded


def migrate(source, destination, *, reset_yield=False, interrupt=lambda: None):
    source, destination = Path(source).resolve(strict=True), Path(destination).resolve()
    state, files, excluded = _prepare_migration(source, destination, reset_yield)
    plan = {"version": 1, "source": str(source), "destination": str(destination),
            "inventory": files, "inventory_sha256": gov.digest(files), "reset_yield": reset_yield,
            "excluded": excluded}
    if destination.exists():
        marker = destination / "migration.json"
        if marker.is_file() and json.loads(marker.read_text(encoding="utf-8")) == plan:
            validate_migrated(destination)
            return plan
        raise ValueError("Destination already exists")
    stage = destination.with_name(destination.name + ".migrating")
    if stage.exists():
        marker = stage / "migration-plan.json"
        if not marker.is_file() or json.loads(marker.read_text(encoding="utf-8")) != plan:
            raise ValueError("Unrecognized interrupted migration")
    else:
        stage.mkdir(parents=True)
        gov.atomic(stage / "migration-plan.json", plan)
    for name, expected in files.items():
        if name in excluded:
            continue
        src, dst = source / name, stage / name
        if not src.resolve().is_relative_to(source) or not dst.resolve().is_relative_to(stage):
            raise ValueError("Unsafe migration path")
        if dst.is_file() and sha(dst) == expected:
            continue
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(src, dst)
        if sha(dst) != expected:
            raise ValueError("Source changed during migration")
    interrupt()
    if inventory(source) != files:
        raise ValueError("Source changed during migration")
    allowed = set(files) | {"migration-plan.json", "migration.json", "lifecycle.jsonl", gov.DATABASE,
                            gov.DATABASE + "-journal", "migration-original-control.json", "migration-original-state.json"}
    if set(inventory(stage)) - allowed:
        raise ValueError("Unexpected files in migration staging")
    gov.append(stage, {"id": gov.digest(["legacy_import", plan["inventory_sha256"]]),
                       "event": "legacy_import", "inventory_sha256": plan["inventory_sha256"],
                       "checkpoint": state.get("checkpoint"), "decisions": len(state["decisions"]),
                       "attempts": sum(map(len, state["attempts"].values()))})
    control = stage / "control.json"
    if control.exists():
        shutil.copyfile(control, stage / "migration-original-control.json")
    gov.atomic(control, {"signal": "stop", "at": gov.utc()})
    if reset_yield:
        shutil.copyfile(stage / "state.json", stage / "migration-original-state.json")
        gov.atomic(stage / "state.json", dict(state, yield_sha256=None))
    gov.atomic(stage / "migration.json", plan)
    # Windows scanners may briefly hold a recently written directory.
    import time
    for attempt in range(6):
        try:
            stage.rename(destination)
            break
        except PermissionError as exc:
            if getattr(exc, "winerror", None) not in (5, 32) or attempt == 5:
                raise
            time.sleep(.05 * (attempt + 1))
    return plan


def validate_migrated(root, *, new_receipt=None):
    """Verify the untouched imported checkpoint before a new owner adopts it."""
    root = Path(root).resolve(strict=True)
    plan = json.loads((root / "migration.json").read_text(encoding="utf-8"))
    files = plan["inventory"]
    if plan.get("version") != 1 or gov.digest(files) != plan["inventory_sha256"]:
        raise ValueError("Invalid migration inventory")
    events = gov.read_events(root)
    if len(events) != 1 or events[0].get("event") != "legacy_import" or events[0].get("inventory_sha256") != plan["inventory_sha256"]:
        raise ValueError("Migration lifecycle differs from the imported checkpoint")
    for name, expected in files.items():
        path = root / name
        if not path.resolve().is_relative_to(root):
            raise ValueError("Unsafe migration inventory path")
        if name in plan.get("excluded", []) or name == "control.json":
            continue
        if name == "state.json" and plan.get("reset_yield"):
            original = root / "migration-original-state.json"
            if sha(original) != expected:
                raise ValueError("Original state backup differs")
            old = json.loads(original.read_text(encoding="utf-8-sig"))
            if json.loads(path.read_text(encoding="utf-8-sig")) != dict(old, yield_sha256=None):
                raise ValueError("Migrated state differs")
        elif not path.is_file() or sha(path) != expected:
            raise ValueError("Migrated evidence changed")
    for name in plan.get("excluded", []):
        path = root / name
        if path.exists() and (new_receipt is None or path.resolve() != Path(new_receipt).resolve() or sha(path) == files[name]):
            raise ValueError("Old yield receipt was copied")
    allowed = set(files) | {"migration-plan.json", "migration.json", "lifecycle.jsonl", gov.DATABASE, "control.json",
                            "migration-original-control.json", "migration-original-state.json"}
    if new_receipt is not None and Path(new_receipt).resolve().is_relative_to(root):
        allowed.add(Path(new_receipt).resolve().relative_to(root).as_posix())
    if set(inventory(root)) - allowed:
        raise ValueError("Unexpected files in migrated state")
    check_quiescent(root, include_yield=True)
    return plan


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("source", type=Path)
    p.add_argument("destination", type=Path)
    p.add_argument("--acknowledge-quiescent", action="store_true", required=True)
    p.add_argument("--reset-yield", action="store_true", help="Exclude prior receipts and require a new yield")
    args = p.parse_args()
    print(json.dumps(migrate(args.source, args.destination, reset_yield=args.reset_yield), indent=2))
