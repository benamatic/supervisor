"""Single-writer control records. Call mutating functions under agency ownership."""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import sqlite3
from contextlib import contextmanager
import time
import uuid
from datetime import datetime, timezone

VERSION = 1
POLICY = "incumbent-v1"
LIMITS = {"phase_seconds": 600, "task_seconds": 7200, "model_calls": 64,
          "repair_attempts": 3, "infrastructure_retries": 1, "cleanup_seconds": 210}
TRANSITIONS = {
    "assigned": {"executing", "blocked", "quarantined", "interrupted"},
    "executing": {"validating", "prepared", "blocked", "failed", "quarantined", "interrupted"},
    "prepared": {"transferred", "quarantined", "interrupted"},
    "transferred": set(),
    "validating": {"accepted", "failed", "blocked", "quarantined", "interrupted"},
    "accepted": set(), "failed": set(), "blocked": set(), "quarantined": set(),
    "interrupted": set(),
}
DATABASE = "lifecycle.sqlite"


class BudgetExceeded(TimeoutError):
    pass


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False,
                      allow_nan=False).encode("utf-8")


def digest(value):
    return hashlib.sha256(canonical(value)).hexdigest()


def utc():
    return datetime.now(timezone.utc).isoformat()


def atomic(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_name(path.name + "." + uuid.uuid4().hex + ".tmp")
    try:
        with temp.open("xb") as f:
            f.write(canonical(value) + b"\n")
            f.flush()
            os.fsync(f.fileno())
        os.replace(temp, path)
    finally:
        temp.unlink(missing_ok=True)


def _initialize(db, root):
    """Import the old history once, in the same transaction as schema creation."""
    db.execute("BEGIN IMMEDIATE")
    if db.execute("PRAGMA user_version").fetchone()[0] == 0:
        db.execute("""CREATE TABLE events (
            seq INTEGER PRIMARY KEY, id TEXT NOT NULL UNIQUE,
            event TEXT NOT NULL, attempt_id TEXT, outcome TEXT, body TEXT NOT NULL
        )""")
        db.execute("CREATE INDEX events_attempt ON events(attempt_id, event, seq)")
        db.execute("CREATE INDEX events_type ON events(event, seq)")
        legacy = root / "lifecycle.jsonl"
        if legacy.exists():
            with legacy.open("rb") as stream:
                for line in stream:
                    try:
                        row = json.loads(line)
                    except ValueError:
                        if not line.endswith(b"\n"):
                            break  # Previous writer may have been interrupted mid-record.
                        raise
                    _insert(db, row)
        db.execute("PRAGMA user_version = 1")
    db.commit()


@contextmanager
def _database(root, *, write=False):
    root = Path(root).resolve()
    path = root / DATABASE
    if write:
        root.mkdir(parents=True, exist_ok=True)
    # A dashboard may inspect a legacy or uninitialized installation without
    # creating files. Only the coordinator persists the one-time import.
    transient = not write and not path.exists()
    db = sqlite3.connect(":memory:" if transient else path if write else path.as_uri() + "?mode=ro",
                         uri=not write and not transient, timeout=10)
    try:
        version = db.execute("PRAGMA user_version").fetchone()[0]
        if version == 0:
            if not write and not transient:
                # A first writer may have created the file before committing its schema.
                db.close()
                db = sqlite3.connect(":memory:")
            _initialize(db, root)
        elif version != VERSION:
            raise ValueError("Unsupported lifecycle database version")
        if write:
            db.execute("BEGIN IMMEDIATE")
        else:
            db.execute("BEGIN")
        yield db
        db.commit()
    except BaseException:
        db.rollback()
        raise
    finally:
        db.close()


def _insert(db, row):
    db.execute("INSERT INTO events(id, event, attempt_id, outcome, body) VALUES (?, ?, ?, ?, ?)",
               (row["id"], row["event"], row.get("attempt_id"), row.get("to"),
                canonical(row).decode("utf-8")))


def _rows(db, sql, parameters=()):
    return [json.loads(row[0]) for row in db.execute(sql, parameters)]


def read_events(root):
    with _database(root) as db:
        return _rows(db, "SELECT body FROM events ORDER BY seq")


def attempt_events(root, attempt_id):
    with _database(root) as db:
        return _rows(db, "SELECT body FROM events WHERE attempt_id=? ORDER BY seq", (attempt_id,))


def phase_count(root, attempt_id, proposal_attempt=None):
    if not attempt_id:
        return 0
    with _database(root) as db:
        return db.execute("SELECT count(*) FROM events WHERE attempt_id IN (?, ?) AND event='phase_started'",
                          (attempt_id, proposal_attempt)).fetchone()[0]


def recent_events(root, event_type, limit=3):
    with _database(root) as db:
        return _rows(db, "SELECT body FROM events WHERE event=? ORDER BY seq DESC LIMIT ?",
                     (event_type, limit))[::-1]


def _attempt_state(db, attempt_id):
    row = db.execute("SELECT outcome FROM events WHERE attempt_id=? AND event='transition' "
                     "ORDER BY seq DESC LIMIT 1", (attempt_id,)).fetchone()
    return row[0] if row else None


def attempt_state(root, attempt_id):
    with _database(root) as db:
        return _attempt_state(db, attempt_id)


def event_exists(root, event_id):
    with _database(root) as db:
        return db.execute("SELECT 1 FROM events WHERE id=?", (event_id,)).fetchone() is not None


def append(root, event, *, allow_existing=True):
    """Commit an event and its transition check under a single write transaction."""
    with _database(root, write=True) as db:
        old = db.execute("SELECT body FROM events WHERE id=?", (event["id"],)).fetchone()
        if old:
            if not allow_existing:
                raise ValueError("Phase already launched for this attempt")
            row = json.loads(old[0])
            if any(row.get(k) != v for k, v in event.items()):
                raise ValueError("Conflicting lifecycle event ID")
            return row
        if event["event"] == "transition":
            aid, before, after = event["attempt_id"], event["from"], event["to"]
            if not aid or _attempt_state(db, aid) != before:
                raise ValueError("Stale lifecycle transition")
            if (before is None and after != "assigned") or (before is not None and after not in TRANSITIONS[before]):
                raise ValueError("Illegal lifecycle transition")
        row = dict(event, version=VERSION, at=utc())
        _insert(db, row)
        return row


def contract(task, baseline, run_id, attempt_id, policy=POLICY, limits=None, resources=None):
    requested = limits or {}
    if set(requested) - set(LIMITS):
        raise ValueError("Unknown budget")
    budget = {}
    for key, ceiling in LIMITS.items():
        value = requested.get(key, ceiling)
        if type(value) is not int or value < 1 or value > ceiling:
            raise ValueError("Invalid budget " + key)
        budget[key] = value
    scope = task.get("scope")
    if not isinstance(scope, list) or not scope or len(scope) != len(set(scope)):
        raise ValueError("Invalid contract scope")
    for name in scope:
        if not isinstance(name, str):
            raise ValueError("Invalid contract scope")
        if name == ".":
            continue
        path = PurePosixPath(name.rstrip("/"))
        if (not path.parts or path.is_absolute() or ".." in path.parts or "\\" in name or ":" in name
                or name.rstrip("/") != path.as_posix()):
            raise ValueError("Unsafe contract scope")
    resources = resources or ["stage", "independent_validation"]
    if (not isinstance(resources, list) or len(set(resources)) != len(resources)
            or set(resources) - {"stage", "independent_validation", "read_only_references"}):
        raise ValueError("Invalid contract resources")
    acceptance = task.get("criteria", [])
    if not isinstance(acceptance, list) or not acceptance or any(not isinstance(c, str) or not c for c in acceptance):
        raise ValueError("Invalid acceptance criteria")
    acceptance_id = task.get("test_id") or task["id"]
    queue = task.get("queue", "integration")
    if queue not in ("integration", "break-fix"):
        raise ValueError("Unknown engineering queue")
    result = {"version": VERSION, "run_id": run_id, "attempt_id": attempt_id,
              "task_id": task["id"], "objective": task.get("summary") or task["id"],
              "baseline": {k: baseline[k] for k in ("source_id", "tree_id", "candidate_id")},
              "scope": scope, "resources": resources, "acceptance": acceptance,
              "acceptance_id": acceptance_id, "acceptance_sha256": digest([acceptance_id, acceptance]), "policy": policy,
              "budgets": budget, "stops": ["operator", "budget", "scope", "identity", "uncertain_ownership"],
              "evidence": task.get("evidence", []), "queue": queue,
              "requirement_ids": task.get("requirement_ids", []),
              "lineage": task.get("lineage"), "priority": task.get("priority", 0),
              "dependencies": task.get("dependencies", [])}
    if task.get("task_revision"):
        result["task_revision"] = task["task_revision"]
    result["contract_hash"] = digest(result)
    return result


def transition(root, contract, before, after, reason, **details):
    if (before is None and after != "assigned") or (before is not None and after not in TRANSITIONS[before]):
        raise ValueError("Illegal task transition")
    aid = contract["attempt_id"]
    return append(root, {"id": digest([aid, before, after]), "event": "transition",
                         "run_id": contract["run_id"], "task_id": contract["task_id"],
                         "attempt_id": aid, "policy": contract["policy"],
                         "contract_hash": contract["contract_hash"], "baseline": contract["baseline"],
                         "from": before, "to": after, "reason": reason, **details})


def phase_start(root, contract, phase, calls, started, *, preset=None):
    if calls > contract["budgets"]["model_calls"]:
        raise BudgetExceeded("Model call budget exhausted")
    if time.time() - started >= contract["budgets"]["task_seconds"]:
        raise BudgetExceeded("Task deadline exhausted")
    aid = contract["attempt_id"]
    event_id = digest([aid, "phase", phase])
    append(root, {"id": event_id, "event": "phase_started",
                  "run_id": contract["run_id"], "task_id": contract["task_id"],
                  "attempt_id": aid, "policy": contract["policy"], "phase": phase,
                  "usage": {"model_calls": 1, "tokens": None, "cost": None},
                  **({"requested_model": preset["model"], "reasoning_effort": preset["reasoning_effort"],
                      **({"engine": preset["engine"], "provider": preset["provider"]} if "engine" in preset else {})}
                     if preset is not None else {})}, allow_existing=False)


def discovery(root, contract, finding):
    """Store a proposal for triage. This record never authorizes work."""
    if not isinstance(finding, dict) or not finding.get("summary") or not finding.get("evidence"):
        raise ValueError("Discovery requires summary and reproducible evidence")
    key = digest({"summary": finding["summary"], "evidence": finding["evidence"]})
    return append(root, {"id": digest(["discovery", contract["attempt_id"], key]),
                         "event": "discovery", "run_id": contract["run_id"],
                         "task_id": contract["task_id"], "attempt_id": contract["attempt_id"],
                         "discovery_id": key, "finding": finding, "triage": "pending"})


def recover(root):
    """Open the store before reconciling abandoned external work."""
    with _database(root, write=True):
        pass


def admission(*, expected, observed, scoped, reviewed, validated, stopped=False):
    """Final trusted gate shared with the protected fixture evaluator."""
    if stopped or expected != observed or not scoped or not reviewed or not validated:
        raise ValueError("Candidate failed identity, scope, review, validation or stop gate")


def finish(root, active, outcome, reason):
    contract = active.get("contract")
    if not contract:
        return
    current = attempt_state(root, contract["attempt_id"])
    if current == outcome:
        return
    if current is None or not TRANSITIONS[current]:
        raise ValueError("Conflicting terminal task outcome")
    transition(root, contract, current, outcome, reason)


def _cursor(db):
    return db.execute("SELECT seq, id FROM events ORDER BY seq DESC LIMIT 1").fetchone() or (0, None)


def cursor(root):
    with _database(root) as db:
        return _cursor(db)


def events_since(root, offset, last_id=None):
    """Read an indexed suffix; reset if the previous cursor no longer exists."""
    with _database(root) as db:
        if offset and db.execute("SELECT id FROM events WHERE seq=?", (offset,)).fetchone() != (last_id,):
            offset = 0
        _, event_id = _cursor(db)
        return offset, event_id, _rows(db, "SELECT body FROM events WHERE seq>? ORDER BY seq", (offset,))

# Operation budgets are opt-in operator profile settings. Each remains bounded
# by the task deadline and the corresponding hard ceiling.
OPERATION_LIMITS = {"build": (1800, 7200), "test": (1800, 7200),
                    "guest": (1800, 7200), "cleanup": (210, 600)}


def operation_seconds(config, operation):
    """Return an explicitly configured operation budget or its legacy default."""
    default, ceiling = OPERATION_LIMITS[operation]
    requested = config.get("operation_budgets") or {}
    if not isinstance(requested, dict) or set(requested) - set(OPERATION_LIMITS):
        raise ValueError("Invalid operation budgets")
    for name, value in requested.items():
        if type(value) is not int or not 1 <= value <= OPERATION_LIMITS[name][1]:
            raise ValueError("Invalid operation budget: " + name)
    return requested.get(operation, default)
