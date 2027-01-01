"""Operator telemetry only. No QA decision or evidence reader consumes these events."""
from datetime import datetime, timezone
import json
import os
from pathlib import Path
from supervisor import governance


def preference(cfg, root=None):
    path = Path(cfg["state_dir"]) if cfg.get("state_dir") else None
    if path and len(path.parents) >= 4 and path.parents[2].name == "intakes" and path.parents[3].name == "agency":
        path = path.parents[3]
    if not path and root:
        path = root / "agency"
    file = path / "qa-recovery.json" if path else None
    default = isinstance(cfg.get("recovery"), dict) and cfg["recovery"].get("enabled") is True
    try:
        value = json.loads(file.read_text("utf8")) if file else default
    except FileNotFoundError:
        value = default
    except (ValueError, OSError):
        value = False
    return file, dict(enabled=value is True, revision=governance.digest([str(file), value is True]))


def enabled(cfg):
    return preference(cfg)[1]["enabled"]


def configure(cfg, root, data):
    from native_qa.locking import try_lock
    from engine_settings import RevisionConflict
    if set(data) != {"enabled", "revision"} or type(data["enabled"]) is not bool:
        raise ValueError("Choose on or off for Assisted QA")
    path, _ = preference(cfg, root)
    path.parent.mkdir(parents=True, exist_ok=True)
    lock = try_lock(path.with_suffix(".lock"))
    if not lock:
        raise RevisionConflict("QA settings busy. Refresh and try again.")
    with lock:
        if preference(cfg, root)[1]["revision"] != data["revision"]:
            raise RevisionConflict("QA settings changed. Refresh and try again.")
        governance.atomic(path, data["enabled"])
    return {"state": "enabled" if data["enabled"] else "disabled"}


EVENTS = {
    "start": "QA started",
    "discover": "Checking available testing environments",
    "launch": "Launching source in a disposable Windows VM",
    "screen": "Captured the initial Windows screen for test planning",
    "plan": "Choosing tests for the approved criteria",
    "correction": "Correcting the proposed checks",
    "rejected": "Plan rejected before execution",
    "provider_timeout": "QA agent timed out and released its worker",
    "test": "Running checks",
    "browser_retry": "Retrying in a fresh offline browser after a file access error",
    "script": "Running the interaction script in the VM",
    "manual": "QA is trying the interaction manually",
    "assisted_trigger": "Assisted QA trigger",
    "assisted": "Recovery is diagnosing the blocked check",
    "assisted_step": "Historical guest action",
    "assisted_replay": "Independent QA is running the corrected check",
    "assisted_stop": "Assisted QA stopped",
    "repair": "Recovery is retrying the interaction with a corrected script",
    "error": "Could not complete the VM interaction",
    "done": "Check processed",
    "missing": "Testing unavailable",
    "feedback": "Reviewing staged code for Engineering",
    "review": "Reviewing the evidence",
    "submit": "Validating the QA report",
}


def classify(event, detail):
    """Diagnostic labels have no authority over the independent result."""
    if event == "provider_timeout" or "QA provider timeout" in detail:
        return "provider_timeout"
    if "unavailable" in detail.lower() and ("runtime" in detail.lower() or "prerequisite" in detail.lower()):
        return "runtime_prerequisite"
    if "locator snapshot" in detail:
        return "unresolved_locator"
    if "QA selection remains invalid" in detail or event in ("correction", "rejected"):
        return "invalid_plan" if event != "correction" else "correction"
    if "evidence" in detail.lower():
        return "evidence_gap"
    return "observer_unavailable"


def note(runtime, event, rows=(), *, detail=""):
    if not getattr(runtime, "cycle", None):
        return
    try:
        path = Path(runtime.cycle) / "evidence" / "qa-activity.jsonl"
        if path.resolve() != path.absolute():
            return
        item = dict(at=governance.utc(), event=event, keys=[[r["id"], r["target_key"]] for r in rows])
        if detail:
            item["detail"] = detail[:300]
            if event in ("correction", "rejected", "missing", "provider_timeout"):
                item["diagnostic"] = detail
                item["classification"] = classify(event, detail)
        if event == "start":
            item["pid"] = os.getpid()
        with path.open("a", encoding="utf8") as log:
            log.write(json.dumps(item) + "\n")
    except (OSError, KeyError, TypeError, ValueError):
        pass  # A display failure must never change a verdict.


def _activity_path(folder):
    path = folder / "evidence/qa-activity.jsonl"
    if path.resolve() != path:
        raise OSError("Linked QA log")
    return path


def _owner_gone(folder):
    from dashboard_data import pid_alive
    try:
        with _activity_path(folder).open("rb") as stream:
            first = json.loads(stream.readline(1024))
            return first["event"] == "start" and pid_alive(first["pid"]) is False
    except (OSError, ValueError, TypeError, KeyError):
        return False


def _event_message(item, checks):
    from dashboard_data import text
    code = item["event"]
    label = EVENTS[code]
    detail = text(item.get("detail"), 300)
    concise = code in ("provider_timeout", "missing", "plan", "correction", "rejected", "assisted_trigger", "assisted_stop")
    names = []
    for key in item["keys"]:
        row = checks.get(tuple(key))
        if row:
            names.append(row["name"] if concise else row.get("expected") or row["name"])
            if code == "test":
                row["attempted"] = True
            if code in ("done", "missing", "rejected"):
                row["status"] = "processed" if code == "done" else ("blocked" if row.get("attempted") else "untested")
    if concise and detail:
        label += " · " + detail
    return " · ".join([label] + names[:8])


def _events(folder, checks, log):
    try:
        with _activity_path(folder).open("rb") as stream:
            for line in stream.read(2**20).splitlines():
                try:
                    item = json.loads(line)
                    at = datetime.fromisoformat(item["at"]).isoformat()
                    log.append(dict(at=at, message=_event_message(item, checks)))
                except (ValueError, KeyError, TypeError):
                    continue
    except OSError:
        pass


FEEDBACK = {"feedback_reviewed": "reviewed", "feedback_revise": "changes requested", "feedback_blocked": "blocked"}


def history(reader, cfg, selected):
    from dashboard_data import CYCLE, HISTORY_LIMIT, text
    runs = []
    view = dict(runs=runs, current=None, detail=None)
    if not cfg.get("state_dir"):
        return view
    root = Path(cfg["state_dir"]).resolve()

    def read_activity(folder, receipt, aid, result, status):
        try:
            report = reader.state_file(folder, "department-result.json") or {}
        except (OSError, ValueError):
            report = {}
        if (
            isinstance(report, dict)
            and governance.digest(report) == receipt["digest"]
            and report.get("assignment_id") == aid
            and report.get("status") in ("passed", "failed", "blocked", *FEEDBACK)
        ):
            if report["status"] in FEEDBACK:
                return report, FEEDBACK[report["status"]]
            result, status = report, report["status"]
            if any(row["status"] == "failed" for row in report["results"]):
                status = "failed"
        else:
            status = "unavailable"
        return result, status

    with reader.lock:
        state = reader.state_file(root, "state.json") or {}
        active = state.get("active") or {}
        folders = (p for p in (root / "runs").glob("cycle-*") if CYCLE.fullmatch(p.name))
        for folder in sorted(folders, reverse=True)[:HISTORY_LIMIT]:
            if folder.resolve() != folder:
                continue
            try:
                binding = reader.state_file(folder, "assignment.json") or {}
            except (OSError, ValueError):
                continue
            if not isinstance(binding, dict) or binding.get("department") != "qa" or any(
                    binding.get(k) != state.get(k) for k in ("contract_sha256", "project_id")):
                continue
            aid = binding.get("assignment_id")
            if not isinstance(aid, str) or not isinstance(binding.get("criterion_keys"), list):
                continue
            receipt = state.get("processed_results", {}).get(aid, {})
            status = "interrupted"
            result = {}
            if (active.get("kind") == "qa" and active.get("assignment_id") == aid
                    and not state.get("reconciliation_required") and not _owner_gone(folder)):
                view["current"] = folder.name
                status = "running"
            elif receipt:
                result, status = read_activity(folder, receipt, aid, result, status)
            run = dict(id=folder.name, started=text(binding.get("created_at"), 40), status=status,
                       title="Final QA" if binding.get("purpose") == "final" else "Sprint " + text(binding.get("sprint_id")))
            if result.get("status") in FEEDBACK:
                run["feedback"] = "Focused check" if result.get("check") else "Code review"
                run["title"] = "Feedback · " + text(binding.get("sprint_id"))
            runs.append(run)
            if folder.name == (selected or runs[0]["id"]):
                view["detail"] = _detail(reader, folder, run, result, binding)
            if len(runs) == 50:
                break
    return view


def _invalid_key(key):
    return not isinstance(key, dict) or not all(
        isinstance(key.get(k), str) for k in ("criterion_id", "target_key")
    )


def _invalid_attempt(attempt):
    return attempt.is_symlink() or attempt.resolve() != attempt or attempt.stat().st_size > 1024 * 1024


def _block_reason(row):
    # Project only known diagnostics from historical reports, never raw model output.
    observed = str(row.get("observed", ""))
    for marker, detail in (
        ("Independent QA could not establish", "Observed behavior did not establish all required outcomes"),
        ("Missing independent assessment", "Independent review was incomplete"),
        ("Independent event capture unavailable", "Independent event capture unavailable"),
        ("pending or incompatible", "The desktop registration needs verification"),
        ("Guest key is unavailable", "The selected key is unavailable on this guest"),
        ("Visible click text", "The control was missing or ambiguous"),
        ("Desktop OCR", "Desktop text recognition did not finish"),
        ("Interaction correction changed expected behavior", "Proposed repair changed a required expectation"),
        ("Require a measured positive change", "Missing before and after readings of the same source"),
        ("Require exact behavioral output", "Missing required exact output"),
        ("QA selection remains invalid", "Plan rejected before execution"),
    ):
        if marker in observed:
            return detail
    return "See the check details"


def _include_verdict(check, row, assisted, log, at):
    if check:
        verdict = row["status"] if row["status"] in ("passed", "failed") else (
            "blocked" if check.get("attempted") else "untested")
        check["status"] = verdict
        for attempt in assisted:
            if attempt["criterion"] == row["id"]:
                attempt["verdict"] = verdict
        if verdict in ("untested", "blocked"):
            reason = _block_reason(row)
            check["reason"] = reason
            log.append(dict(at=at, message=f"{check['name']} · {check['target']} · {verdict.capitalize()} · {reason}"))
        else:
            log.append(dict(at=at, message=f"{check.get('expected') or check['name']} · {check['target']} · {verdict}"))


def _detail(reader, folder, run, result, binding):
    from dashboard_data import text
    log = [dict(at=run["started"], message="QA assignment created")]
    checks = {}
    try:
        assignment = reader.state_file(folder, "department-assignment.json") or {}
    except (OSError, ValueError):
        assignment = {}
    for key in binding["criterion_keys"]:
        if _invalid_key(key):
            continue
        pair = key["criterion_id"], key["target_key"]
        checks[pair] = dict(name=text(pair[0]), target="Any" if pair[1] == "any" else "Unknown", status="pending")
    if not isinstance(assignment, dict) or assignment.get("assignment_id") != binding["assignment_id"]:
        assignment = {}
    for row in assignment.get("criteria") or []:
        if not isinstance(row, dict) or not isinstance(row.get("target"), dict):
            continue
        key = text(row.get("id")), text(row.get("target_key"))
        if key in checks:
            checks[key].update(expected=text(row.get("expected"), 250), target=text(row["target"].get("platform")).capitalize())
    _events(folder, checks, log)
    assisted = []

    def invalid_reference(pair, checks, ref):
        return (
            pair not in checks
            or ref["run"] != binding["assignment_id"]
            or ref["candidate"] != assignment.get("candidate_manifest_sha256")
        )

    for attempt in sorted((folder/"evidence").glob("assisted-*.json"))[:100]:
        try:
            if _invalid_attempt(attempt):
                continue
            data = json.loads(attempt.read_bytes())
            ref = data["binding"]
            pair = ref["criterion"], ref["target"]
            if (invalid_reference(pair, checks, ref)):
                continue
            outcome = text(data["status"],300)
            if run["status"]!="running" and outcome in ("observing","active","recapturing","validating"):
                outcome = "Interrupted"
            assisted.append(dict(model=text(ref["model"],60), criterion=text(pair[0]),
                                 trigger=text(ref["trigger"],300), actions=len(data["history"]), status=outcome))
        except (OSError,KeyError,ValueError,TypeError):
            continue
    if run["status"] != "running":
        for check in checks.values():
            if check["status"] == "processed":
                check["status"] = "unverified"
    if result:
        at = datetime.fromtimestamp((folder / "department-result.json").stat().st_mtime, timezone.utc).isoformat()
        if run.get("feedback"):
            for check in checks.values():
                check["status"] = "feedback only"
            log.append(dict(at=at, message=run["feedback"] + " for Engineering. Final verification still required."))
        for row in result.get("results", []):
            check = checks.get((row["id"], row["target_key"]))
            _include_verdict(check, row, assisted, log, at)
        log.append(dict(at=at, message="QA report recorded"))
    return dict(**run, checks=list(checks.values()), log=log[-300:], assisted=assisted)
