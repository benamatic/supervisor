"""Declared build artifacts confined to one attempt and verified at transfer."""
import json
from pathlib import Path, PurePosixPath
import shutil

from inventory import relative_file, sha, verify_plain_tree


def declarations(config):
    rows = config.get("check_artifacts", [])
    if not isinstance(rows, list):
        raise ValueError("check_artifacts must be an array")
    order = [f"{group}-{i}" for group in ("validation_commands", "test_commands")
             for i, _ in enumerate(config.get(group, []))]
    seen = set()
    for row in rows:
        producer = row["producer"]
        consumers = row["consumers"]
        files = row["files"]
        if (producer in seen or producer not in order or not consumers or
                any(c not in order or order.index(c) <= order.index(producer) for c in consumers)
                or len(consumers) != len(set(consumers)) or not files or len(files) != len(set(files))):
            raise ValueError("Invalid artifact producer, consumers or files")
        for name in files:
            path = PurePosixPath(name)
            if not name or path.is_absolute() or ".." in path.parts or "\\" in name or ":" in name or path.as_posix() != name:
                raise ValueError("Invalid artifact path")
        seen.add(producer)
    return rows


def inventory(root, names):
    verify_plain_tree(root)
    actual = {path.relative_to(root).as_posix() for path in root.rglob("*") if path.is_file()}
    if actual != set(names):
        raise ValueError("Artifact output contains missing or undeclared files")
    return {name: sha(relative_file(root, name)) for name in names}


def prepare_inputs(evidence, scratch, stem, plan, plan_hash, rows):
    """Copy declared outputs from successful producers in this same cycle."""
    inputs = scratch / "artifact-input"
    outputs = scratch / "artifact-output"
    inputs.mkdir()
    outputs.mkdir()
    transfers = {}
    for row in rows:
        if stem not in row["consumers"]:
            continue
        producer = row["producer"]
        record = json.loads((evidence / (producer + ".worker.json")).read_text(encoding="utf-8"))
        if (record.get("exit_code") != 0 or record.get("worker_released") is not True or
                record.get("candidate") != plan["candidate"] or record.get("task_id") != plan["task_id"] or
                record.get("plan_sha256") != plan_hash):
            raise ValueError("Artifact producer lacks current successful evidence")
        source = evidence / ("project-worker-" + producer) / "artifact-output"
        hashes = inventory(source, row["files"])
        if hashes != record.get("artifacts"):
            raise ValueError("Artifact contents changed since production")
        dest = inputs / producer
        dest.mkdir()
        for name in hashes:
            path = relative_file(dest, name)
            path.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(relative_file(source, name), path)
        if inventory(dest, row["files"]) != hashes:
            raise ValueError("Artifact transfer hash mismatch")
        transfers[producer] = hashes
    return inputs, outputs, transfers


def finish(inputs, outputs, transfers, rows, stem):
    expected = {f"{producer}/{name}": digest for producer, files in transfers.items()
                for name, digest in files.items()}
    if inventory(inputs, expected) != expected:
        raise ValueError("Consumer modified transferred artifacts")
    names = next((row["files"] for row in rows if row["producer"] == stem), [])
    return inventory(outputs, names)
