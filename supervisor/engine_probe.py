"""Explicit, bounded native connection checks with durable local receipts."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import uuid

import engine_settings
import engines
import governance


def start(root, role):
    if role not in ("default", *engine_settings.ROLES):
        raise ValueError("Unknown agent role")
    root = Path(root).resolve()
    folder = root / "connection-jobs"
    folder.mkdir(parents=True, exist_ok=True)
    identity = uuid.uuid4().hex
    record = {"id": identity, "role": role, "selection": engine_settings.resolve(root, role),
              "settings_revision": governance.digest(engine_settings.read_settings(root)),
              "state": "queued", "created": time.time()}
    record["tool_version"] = engines.tool_version(record["selection"])
    governance.atomic(folder / (identity + ".json"), record)
    flags = subprocess.CREATE_NO_WINDOW | subprocess.CREATE_NEW_PROCESS_GROUP if os.name == "nt" else 0
    try:
        subprocess.Popen([sys.executable, "-B", str(Path(__file__).resolve()), str(root), identity],
                         stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                         creationflags=flags, start_new_session=os.name != "nt")
    except OSError:
        record["state"] = "failed"
        governance.atomic(folder / (identity + ".json"), record)
        raise
    return {"job": identity, "state": "queued"}


def run(root, identity):
    if len(identity) != 32 or any(c not in "0123456789abcdef" for c in identity):
        raise ValueError("Invalid connection job")
    path = Path(root) / "connection-jobs" / (identity + ".json")
    record = json.loads(path.read_text(encoding="utf-8"))
    from local_service import process_identity
    record.update(state="running", pid=os.getpid(), process_identity=process_identity(os.getpid()))
    governance.atomic(path, record)
    try:
        with tempfile.TemporaryDirectory(prefix="supervisor-connection-") as folder:
            work = Path(folder)
            schema = {"type": "object", "additionalProperties": False, "required": ["ok"],
                      "properties": {"ok": {"type": "boolean"}}}
            (work / "schema.json").write_text(json.dumps(schema), encoding="utf-8")
            cfg = {"mode": "project", "protected_codex_permissions": True, "_config_path": str(root),
                   "_engine_selection": record["selection"]}
            result = engines.planning_request(cfg, record["role"], work, work / "result.json",
                'Return {"ok":true}.', schema_path=work / "schema.json", timeout=90)
            if json.loads((work / "result.json").read_text(encoding="utf-8")) != {"ok": True} or not result["agent_id"]:
                raise ValueError("Native response lacked a valid result or session identity")
            record.update(state="passed", observed=result)
    except Exception as exc:
        kind = getattr(exc, "kind", type(exc).__name__)
        advice = {"authentication": "Authenticate the selected native provider",
                  "local-database": "Repair the native CLI database using its supported recovery procedure",
                  "unsupported-cli": "Install a compatible native CLI version",
                  "missing-cli": "Install the selected native CLI"}
        record.update(state="failed", error=kind,
                      remediation=advice.get(kind, "Check the selected model, native CLI and provider configuration"))
    record["finished"] = time.time()
    governance.atomic(path, record)


def reconcile(root):
    """Mark abandoned checks for review without repeating a provider request."""
    from local_service import process_identity
    folder = Path(root) / "connection-jobs"
    if not folder.is_dir():
        return []
    records = []
    for path in sorted(folder.glob("*.json"), key=lambda p: p.stat().st_mtime, reverse=True)[:50]:
        record = json.loads(path.read_text(encoding="utf-8"))
        if record.get("state") in ("queued", "running") and time.time() - record.get("created", 0) > 120:
            owner = process_identity(record.get("pid")) if record.get("pid") else None
            if not owner or owner != record.get("process_identity"):
                record.update(state="interrupted", finished=time.time(),
                              remediation="Inspect the native session before requesting another check")
                governance.atomic(path, record)
        records.append(record)
    return records


if __name__ == "__main__":
    run(Path(sys.argv[1]), sys.argv[2])
