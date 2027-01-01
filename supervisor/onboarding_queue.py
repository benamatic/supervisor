"""One durable FIFO per OS account. Queue entries contain routing metadata only."""
from contextlib import contextmanager
from pathlib import Path
import re
import time
import uuid

from supervisor import local_service as service


def _base(root):
    return root.parent.parent / "onboarding"


def _path(root):
    return _base(root) / "queue.json"


@contextmanager
def _lock(root):
    from native_qa.locking import try_lock
    base = _base(root)
    base.mkdir(parents=True, exist_ok=True)
    for _ in range(100):
        lock = try_lock(base / "queue.lock")
        if lock:
            with lock:
                yield
            return
        time.sleep(.02)
    raise ValueError("Onboarding queue busy. Refresh and try again.")


def _anchor(root, item):
    path = Path(item["anchor"])
    if not path.is_absolute() or service.control(path) != root.parent / item["workspace"]:
        raise ValueError("Invalid onboarding workspace")
    return path


def _item(source, iid, name, jid=None):
    return dict(anchor=str(source), workspace=service.control(source).name, intake_id=iid,
                name=name, job=jid)


def adopt(source, root):
    """Keep the existing dashboard's open review on upgrade. Never scan archived projects."""
    if root.parent.name != "projects":
        return
    with _lock(root):
        if _path(root).exists():
            return
        pointer = service.read(root / "agency/current-intake.json", {})
        iid = pointer.get("intake_id", "")
        if re.fullmatch("[a-f0-9]{32}", iid):
            state = service.read(root / "agency/intakes" / iid / "intake.json", {})
            if state.get("phase") in ("investigating", "review", "clarification", "error"):
                service.write(_path(root), [_item(source, iid, state.get("project_name") or source.name)])


def active(root, expected=None):
    queue = service.read(_path(root), [])
    if not queue or (expected is not None and queue[0]["intake_id"] != expected):
        raise ValueError("The active onboarding task changed. Refresh before continuing.")
    return _anchor(root, queue[0])


def _draft(root, key):
    if not isinstance(key, str) or not re.fullmatch("[a-f0-9]{32}", key):
        raise ValueError("Invalid onboarding session")
    return _base(root) / "sessions" / key


def upload(root, key, name, raw):
    from supervisor.project_intake import store_attachment
    folder = _draft(root, key)
    with _lock(root):
        if (folder / "submitted.json").exists():
            raise ValueError("This session has already been submitted")
        folder.mkdir(parents=True, exist_ok=True)
        return store_attachment(service.control(folder), name, raw)


def submit(root, data):
    """Each browser submission has its own uploads, anchor, source and engine workspace."""
    key = data.get("session_id")
    folder = _draft(root, key)
    auto = data.get("auto", False)
    if type(auto) is not bool:
        raise ValueError("Invalid Auto mode")
    payload = service.validate({k: v for k, v in data.items() if k not in ("session_id", "auto")})
    if "intake_id" in payload:
        raise ValueError("A new onboarding session must have a fresh intake")
    with _lock(root):
        folder.mkdir(parents=True, exist_ok=True)
        if (folder / "submitted.json").exists():
            raise ValueError("This session has already been submitted")
        record = _enqueue(root, folder, payload, auto=auto)
        service.write(folder / "submitted.json", {"intake_id": record["intake_id"]})
        return record


def submit_direct(source, data):
    """Preserve the synchronous CLI result when free and queue behind a current review."""
    from supervisor import project_intake
    root = service.control(source)
    # A CLI-only account may have no dashboard monitor to retire an approved intake.
    pump(root)
    with _lock(root):
        if service.read(_path(root), []):
            return _enqueue(root, source, data)
        if (root / "agency/current-intake.json").exists():
            raise ValueError("Choose a fresh control folder for the new project")
        iid = data.get("intake_id") or uuid.uuid4().hex
        if not re.fullmatch("[a-f0-9]{32}", iid):
            raise ValueError("Invalid intake ID")
        service.write(_path(root), [_item(source, iid, data["project_name"])])
    try:
        return project_intake.submit(root, {**data, "intake_id": iid})
    finally:
        if not (root / "agency/current-intake.json").exists():
            with _lock(root):
                rows = service.read(_path(root), [])
                if rows and rows[0]["intake_id"] == iid:
                    service.write(_path(root), rows[1:])


def enqueue(source, data):
    root = service.control(source)
    with _lock(root):
        return _enqueue(root, source, service.validate(data))


def _enqueue(root, source, data, *, auto=False):
    queue = service.read(_path(root), [])
    target = service.control(source)
    service.require_current_profile(target)
    if any(row["workspace"] == target.name for row in queue) or (target / "agency/current-intake.json").exists():
        raise ValueError("Use a fresh control folder for a new intake")
    iid, jid = uuid.uuid4().hex, uuid.uuid4().hex
    item = _item(source, iid, data["project_name"], jid)
    record = dict(id=jid, operation="submit", state="queued", created=time.time(),
                  intake_id=iid, source=str(source), control=str(target))
    folder = target / "local-jobs" / jid
    service.write(folder / "request.json", {"operation":"submit", "data":{**data, "intake_id":iid}})
    service.write(folder / "state.json", record)
    item["auto"] = auto
    queue.append(item)
    service.write(_path(root), queue)
    if len(queue) == 1:
        return _launch(root, item)
    return record


def _launch(root, item):
    from supervisor import workspaces
    source = _anchor(root, item)
    folder = service.control(source) / "local-jobs" / item["job"]
    record = service.read(folder / "state.json")
    if record["state"] != "queued":
        return record
    data = service.read(folder / "request.json")["data"]
    if data["intake_id"] != item["intake_id"]:
        raise ValueError("Queued request changed")
    workspaces.register(source)
    return service._launch_job(source, data, jid=item["job"])


def _intake_jobs(target, iid):
    jobs = (service.read(path) for path in (target / "local-jobs").glob("*/state.json"))
    return sorted((j for j in jobs if j and j.get("intake_id") == iid),
                  key=lambda j: j["created"], reverse=True)


def _can_set_aside(target, item, state, jobs):
    iid = item["intake_id"]
    directory = target / "agency/intakes" / iid
    if ((target / "local-service-active").exists() or (directory / "approval.json").exists()
            or (directory / "profile").exists() or state.get("phase") == "approved"
            or state.get("approval_path") or state.get("intake_id", iid) != iid):
        return False
    if state.get("phase") == "error":
        return True
    if not jobs or jobs[0]["state"] not in ("failed", "interrupted"):
        return False
    job = jobs[0]
    if job["id"] == item["job"]:
        return True
    digest = state.get("current_review_sha256")
    if (state.get("phase") != "review" or not digest or job["operation"] != "approve"
            or not re.fullmatch("[0-9a-f]{32}", job["id"])):
        return False
    request = service.read(target / "local-jobs" / job["id"] / "request.json", {})
    data = request.get("data", {})
    return (request.get("operation") == "approve" and data.get("intake_id") == iid
            and data.get("sha256") == digest)


def set_aside(root, iid):
    """Keep failed records intact while allowing the queue to continue."""
    with _lock(root):
        anchor = active(root, iid)
        target = service.control(anchor)
        queue = service.read(_path(root))
        state = service.read(target / "agency/intakes" / iid / "intake.json", {})
        if not _can_set_aside(target, queue[0], state, _intake_jobs(target, iid)):
            raise ValueError("Only a stopped intake can be set aside")
        service.write(_path(root), queue[1:])
    pump(root)
    return {"state": "set aside"}


def set_auto(root, iid, enabled):
    if type(enabled) is not bool or not isinstance(iid, str):
        raise ValueError("Invalid Auto mode")
    with _lock(root):
        queue = service.read(_path(root), [])
        item = next((q for q in queue if q["intake_id"] == iid), None)
        if not item:
            raise ValueError("Onboarding task changed")
        item["auto"] = enabled
        item.pop("notice", None)
        if enabled:
            item.pop("auto_reviews", None)
            item.pop("last_questions", None)
        service.write(_path(root), queue)
    return {"auto": enabled}


def automatic(root, iid):
    queue = service.read(_path(Path(root)), [])
    return bool(queue and queue[0]["intake_id"] == iid and queue[0].get("auto")
                and queue[0]["workspace"] == Path(root).name)


def _advance_auto(root, queue, target):
    """Only dispatch revision-bound planning work, never approval or execution."""
    from supervisor import project_intake
    item = queue[0]
    current = project_intake.status(target)
    if not current or current["intake_id"] != item["intake_id"]:
        return
    digest = current.get("current_review_sha256")
    attempted = item.setdefault("auto_reviews", [])
    questions = current.get("questions", [])
    normalized = sorted(" ".join(q.casefold().split()) for q in questions)
    if not digest or not normalized or digest in attempted or normalized == item.get("last_questions"):
        item.update(auto=False, notice="Auto mode paused because planning repeated the same decision. Review the open questions below.")
    elif len(attempted) >= project_intake.REVIEW_LIMIT:
        item.update(auto=False, notice="Auto mode paused because revisions keep introducing new questions. Review the remaining choices below.")
    else:
        attempted.append(digest)
        item["last_questions"] = normalized
        item.pop("notice", None)
    service.write(_path(root), queue)
    if item["auto"]:
        service._launch_job(Path(item["anchor"]), dict(intake_id=item["intake_id"],
                            reviewed_sha256=digest), operation="auto-plan")


def pump(root):
    """Called by the monitor. Approval and worker exit must both precede the next task."""
    if root.parent.name != "projects" or not _path(root).exists():
        return
    with _lock(root):
        queue = service.read(_path(root), [])
        if not queue:
            return
        item = queue[0]
        target = service.control(_anchor(root, item))
        lock = target / "local-service-active"
        if lock.exists():
            jid = service.read(lock / "job.json", {}).get("id")
            if not jid:
                return
            service.reconcile_jobs(target)
            if service.job_status(Path(item["anchor"]), jid)["state"] != "interrupted":
                return
            (lock / "job.json").unlink(missing_ok=True)
            lock.rmdir()
        state = service.read(target / "agency/intakes" / item["intake_id"] / "intake.json", {})
        if item.get("auto") and state.get("phase") == "clarification":
            _advance_auto(root, queue, target)
            return
        if item.get("auto") and state.get("phase") in ("review", "error"):
            item["auto"] = False
            service.write(_path(root), queue)
        if state.get("phase") == "approved":
            queue.pop(0)
            service.write(_path(root), queue)
        if queue and queue[0]["job"]:
            _launch(root, queue[0])


def approval_status(root, workspace, iid, jid):
    """Read the approving tab's job even after the FIFO advances."""
    if (root.parent.name != "projects" or not re.fullmatch("[0-9a-f]{24}", workspace)
            or not re.fullmatch("[0-9a-f]{32}", iid) or not re.fullmatch("[0-9a-f]{32}", jid)):
        raise ValueError("Invalid approval reference")
    target = root.parent / workspace
    if target.is_symlink() or service.read(target / "agency/current-intake.json", {}).get("intake_id") != iid:
        raise ValueError("The approval workspace has changed")
    job = service.read(target / "local-jobs" / jid / "state.json", {})
    if job.get("id") != jid or job.get("operation") != "approve" or job.get("intake_id") != iid:
        raise ValueError("Approval job does not match this project")
    if job["state"] == "completed":
        receipt = job.get("intake", {})
        if receipt.get("state") != "approved" or receipt.get("intake_id") != iid:
            raise ValueError("Missing project approval")
    return {"state": job["state"]}


def view(root):
    from supervisor import project_intake
    from supervisor.service_web import clean
    queue = service.read(_path(root), [])
    rows = [dict(name=item["name"], workspace=item["workspace"], intake_id=item["intake_id"], auto=item.get("auto", False),
                 notice=item.get("notice")) for item in queue]
    response = dict(queue=rows, jobs=[], intake=None, observed_at=time.time())
    if queue:
        item = queue[0]
        target = service.control(_anchor(root, item))
        status = project_intake.status(target)
        if status and status["intake_id"] != item["intake_id"]:
            raise ValueError("Onboarding workspace changed")
        if status and status["phase"] == "clarification" and item.get("auto"):
            status["auto_pending"] = True
        response["intake"] = status
        jobs = _intake_jobs(target, item["intake_id"])
        response["can_set_aside"] = _can_set_aside(target, item, status or {}, jobs)
        response["jobs"] = clean(jobs[:100])
    return response
