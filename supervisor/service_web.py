"""Browser projections and scoped mutations for the local service."""
import json
from pathlib import Path
import sys
import time
from functools import lru_cache
from urllib.parse import urlsplit, parse_qs

ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


@lru_cache(maxsize=16)
def projection(profile):
    from dashboard_data import SnapshotReader
    return SnapshotReader(profile)


def profile_for(root):
    from local_service import project_profile
    return project_profile(root)


def settings_root(root):
    import engine_settings
    return engine_settings.machine_root(root) or previous_settings_root(root)


def previous_settings_root(root):
    from local_service import read
    profile = profile_for(root)
    cfg = read(profile, {})
    value = cfg.get("engine_settings_root")
    if value:
        return (profile.parent / value).resolve()
    return profile if profile.exists() else root / "agency"


def snapshot(source, root):
    from local_service import compatibility_status
    compatibility = compatibility_status(root)
    if compatibility:
        return {"prepared": True, **compatibility}
    profile = profile_for(root)
    if not profile.exists():
        state = root / "agency/onboarding.json"
        from supervisor.supervisor_feed import intake_history
        return {"prepared": False, "source": Path(source).name, "agent_history": clean(intake_history(root)), "onboarding":
                clean(json.loads(state.read_text(encoding="utf-8"))) if state.exists() else {}}
    view = projection(profile).snapshot()
    view.pop("evidence", None)
    if "agent_history" in view and profile == root/"agency/profile/project.json":
        from supervisor.supervisor_feed import intake_history
        view["agent_history"] = intake_history(root) + view["agent_history"]
    return {"prepared": True, **clean(view)}


def clean(value):
    from dashboard_data import text
    if isinstance(value, str):
        return text(value, 8000)
    if isinstance(value, list):
        return [clean(v) for v in value[:500]]
    if isinstance(value, dict):
        return {k: clean(v) for k, v in value.items()
                if k.lower() not in {"path", "root", "source", "control", "directory", "log",
                                     "token", "credentials", "pid", "state_dir"}}
    return value if type(value) in (bool, int, float) or value is None else None


def result_view(action, result):
    """Return only the fields needed by the browser after a control operation."""
    if not isinstance(result, dict):
        return {"state": "recorded"}
    allowed = {
        "queue-submit": ("id", "operation", "state", "created"),
        "submit": ("id", "operation", "state", "created"),
        "local-plan": ("id", "operation", "state", "created"),
        "decision-options": ("id", "operation", "state", "created"),
        "clarify": ("id", "operation", "state", "created"),
        "approve": ("id", "operation", "state", "created"),
        "release-check": ("id", "operation", "state", "created"),
        "resume": ("started_pid", "state"),
        "workflow-decision": ("state",),
        "qa-request": ("state",),
        "resolve-blocker": ("exit_code", "output"),
        "pause": ("exit_code",), "stop": ("exit_code",),
    }.get(action)
    if action == "approve" and "admission" in result:
        return {"state": result["state"], "intake_id": result["intake_id"], "profile": result["profile"],
                "project_status": result["admission"]["status"], "start_required": result["start_required"]}
    if action == "release-check" and "release_ready" in result:
        return {key: result[key] for key in ("status", "release_ready", "reason", "exit_code")}
    if allowed:
        return {k: result[k] for k in allowed if k in result and k != "started_pid"} or {"state": "recorded"}
    return clean(result)


def onboarding_jobs(root, observed):
    """Read the active job between monitor ticks without reconciling on GET."""
    from local_service import read
    jobs = observed.get("jobs", [])
    jid = read(root / "local-service-active/job.json", {}).get("id")
    if not jid and jobs and jobs[0].get("state") in ("starting", "running"):
        jid = jobs[0]["id"]
    if isinstance(jid, str) and len(jid) == 32 and all(c in "0123456789abcdef" for c in jid):
        latest = read(root / "local-jobs" / jid / "state.json")
        if latest:
            jobs = [latest] + [j for j in jobs if j["id"] != jid]
    return clean(jobs)


def browser_status(source, root):
    from local_service import read, observation, profile_context, compatibility_status
    compatibility = compatibility_status(root)
    if compatibility:
        return compatibility
    from onboarding_stages import project
    import hashlib
    profile_path, profile, intake_agency, agency, runtime = profile_context(root)
    if profile.get("profile_version") == 2:
        from supervisor.completion import project_status
        from supervisor import project_intake
        progress = project_status(profile)
        observed = observation(root)
        # The authenticated operator can inspect the delivery location and usage
        # instructions of an admitted completion directly from its shared record.
        return {"intake": project_intake.status(root), "progress": progress,
                "status": progress["status"], "release_ready": progress["release_ready"],
                "reason": progress["reason"], "completion": progress.get("completion"),
                "jobs": onboarding_jobs(root, observed), "observed_at": observed.get("observed")}
    plan = agency / "plan.json"
    state = read(agency / "onboarding.json", {})
    progress = read((profile_path.parent / profile["state_dir"]).resolve() / "state.json", {}) if profile.get("state_dir") else {}
    observed = observation(root)
    prerequisites = []
    if not observed.get("git_available"):
        prerequisites.append("Install Git")
    readiness = observed.get("readiness", {"ready": False, "blocker": "Checking onboarding readiness"})
    if not readiness["ready"]:
        prerequisites.append(readiness.get("blocker") or "Configure the onboarding engine")
    discovery = read(agency / "product-discovery.json", {})
    commands = read(agency / "commands.json", {})
    for item in [*discovery.get("prerequisites", []), *commands.get("build_prerequisites", []),
                 *commands.get("dependency_prerequisites", [])]:
        if isinstance(item, dict) and item.get("reason"):
            from dashboard_data import text
            from pathlib import PurePosixPath, PureWindowsPath
            def relative(value):
                if (not isinstance(value, str) or PurePosixPath(value).is_absolute()
                        or PureWindowsPath(value).drive or ".." in PurePosixPath(value).parts or "\\" in value):
                    return None
                return text(value, 300)
            prerequisites.append({"title": text(item["reason"], 600), "kind": text(item.get("kind"), 80),
                "source": relative(item.get("source")), "cwd": relative(item.get("cwd")),
                "target": text(item.get("target"), 100), "platform": text(item.get("platform"), 40),
                "state": "requires verification"})
    if state.get("stage") in ("approved", "prepared", "intake") and not runtime:
        prerequisites.append("Select the pinned runtime to continue preparation")
    from supervisor import project_intake
    return {"intake": project_intake.status(root), "source": Path(source).name, "stages": clean(project(intake_agency, service_root=root, profile_path=profile_path)),
            "external_profile": profile_path != root / "agency/profile/project.json", "prerequisites": prerequisites, "onboarding": clean({k: state.get(k) for k in
            ("mode", "stage", "objective", "desktop_scope", "planning_accounting")}),
            "plan_sha256": hashlib.sha256(plan.read_bytes()).hexdigest() if plan.exists() else
                profile.get("approved_plan", {}).get("sha256"),
            "plan": clean(read(plan, {})), "progress": clean({k: progress.get(k) for k in
                ("status", "cycle", "active", "reconciliation_required", "last_result")}),
            "jobs": onboarding_jobs(root, observed), "observed_at": observed.get("observed")}


def agency_leases(root):
    from local_service import read
    from contextlib import closing
    import sqlite3
    import governance
    profile_path = profile_for(root)
    profile = read(profile_path, {})
    project = (profile.get("native_qa") or {}).get("project")
    if not project and profile.get("project_id"):
        project = "p-" + profile["project_id"]
    state = profile.get("state_dir")
    if not project or not state:
        return {"leases": [], "revision": governance.digest([])}
    location = (profile_path.parent / state / "native-qa/native.sqlite").resolve()
    if not location.is_file():
        return {"leases": [], "revision": governance.digest([])}
    with closing(sqlite3.connect(location.as_uri() + "?mode=ro", uri=True)) as db:
        db.row_factory = sqlite3.Row
        leases = [dict(row) for row in db.execute(
            "SELECT id,platform,state,memory,expires,cancelled FROM leases WHERE project=? AND state!='closed' ORDER BY id",
            (project,))]
    for row in leases:
        directory = location.parent / "local-web" / row["id"]
        if row["platform"]=="windows" and (location.parent/"sandboxes"/row["id"]/"vm.json").is_file():
            row["preview"]="sandbox"
        if row["platform"] == "web" and (directory / "ready.json").is_file():
            row["preview"] = "chromium"
    return {"leases": leases, "revision": governance.digest(leases)}


def console_request(root, request):
    from native_qa import browser_console
    if not request.get("agency"):
        from supervisor import infrastructure
        from supervisor.native_selection import selection_path, machine_selection
        location = native_root(root)
        if selection_path(root) == machine_selection(root):
            browser_console.console.require_owner(location, request["instance"], infrastructure.scope(root))
        return browser_console.interact(location,request)
    from local_service import read
    identity = browser_console.console._identity(request["instance"])
    lease = next((row for row in agency_leases(root)["leases"]
                  if row["id"] == identity and not row["cancelled"]), None)
    if not lease:
        raise ValueError("QA consoles require an active lease in this project")
    path = profile_for(root)
    location = (path.parent / read(path)["state_dir"]).resolve() / "native-qa"
    if lease.get("preview")=="sandbox":
        from native_qa import hidden_desktop
        folder=location/"sandboxes"/identity
        if request["op"]!="frame" or folder.resolve()!=folder or lease["state"] not in ("ready","running") or lease["expires"]<=time.time():
            raise ValueError("Sandbox preview is read-only and requires a live lease")
        state=read(folder/"vm.json")
        if state["name"]!="sqa-"+identity or state["folder"]!=str(folder):
            raise ValueError("Wrong Sandbox owner")
        data=browser_console.png(hidden_desktop.frame(folder,state["sandbox"]))
        if not any(row["id"]==identity and not row["cancelled"] and row["state"] in ("ready","running")
                   and row.get("preview")=="sandbox" and row["expires"]>time.time()
                   for row in agency_leases(root)["leases"]):
            raise ValueError("Sandbox preview expired")
        return data
    if lease.get("preview") == "chromium" and request["op"] == "frame":
        import base64
        from native_qa.local_web import LocalWeb
        folder = location / "local-web" / identity
        if folder.resolve() != folder or (folder / "closed").exists():
            raise ValueError("Browser lease unavailable")
        result = LocalWeb(folder.parent).request(folder, "action", {"operation": "screenshot"})
        if not result.get("passed") or not result.get("png_base64"):
            raise ValueError("Browser frame unavailable")
        return base64.b64decode(result["png_base64"], validate=True)
    if lease["platform"] not in ("windows","linux"):
        raise ValueError("This provider does not support interactive control")
    return browser_console.agency_transport(location / "vms" / identity,identity,request)


def cancel_agency_lease(root, data):
    from local_service import read
    from engine_settings import RevisionConflict
    from native_qa.manager import Manager
    import re
    if set(data) != {"lease", "revision", "confirm"} or not re.fullmatch(r"[0-9a-f]{32}", str(data["lease"])):
        raise ValueError("A valid owned lease and confirmation are required")
    if data["confirm"] != data["lease"]:
        raise ValueError("Confirm the exact agency lease ID")
    current = agency_leases(root)
    if data["revision"] != current["revision"]:
        raise RevisionConflict("Agency leases changed; refresh before cancelling")
    if not any(row["id"] == data["lease"] for row in current["leases"]):
        raise ValueError("Lease is not owned by this project")
    profile_path = profile_for(root)
    profile = read(profile_path)
    project = (profile.get("native_qa") or {}).get("project") or "p-"+profile["project_id"]
    location = (profile_path.parent / profile["state_dir"] / "native-qa").resolve()
    manager = Manager(location, {})
    lease = manager.lease(data["lease"])
    if lease["project"] != project or lease["state"] == "closed":
        raise RevisionConflict("Agency lease changed before cancellation")
    manager.cancel(data["lease"])
    return {"lease": data["lease"], "state": "cancellation-requested"}


def _serve_status(compatibility_status, root, profile, SnapshotReader):
    if compatibility_status(root) or not profile.exists():
        return {"older": []}
    rows, incomplete = SnapshotReader(profile).older_exchanges()
    return {"older": [clean(row) for row in rows], "incomplete": incomplete}


def _select_scope(q):
    dimensions = {"role", "engine", "provider", "connection", "model", "settings_revision"}
    scopes = {"task", "queue", "attempt", "outcome"}
    if set(q) - ({"since", "until"} | dimensions | scopes) or any(
        len(v) != 1 or len(v[0]) > 161 for v in q.values()
    ):
        raise ValueError("Invalid KPI filter")
    cohort = {key: q[key][0] for key in dimensions if q.get(key, [""])[0]}
    scope = {key: q[key][0] for key in scopes if q.get(key, [""])[0]}
    return cohort, scope


def _default_profile(profile, scope, cohort):
    return profile.exists() and not (scope or cohort)


def _check_pagination(offset, limit):
    if offset < 0 or not 1 <= limit <= 200:
        raise ValueError("Invalid pagination")


def get(source, root, path):
    route = urlsplit(path)
    if route.path == "/api/onboarding":
        from supervisor import onboarding_queue
        return onboarding_queue.view(root)
    if route.path == "/api/approval-status":
        from supervisor import onboarding_queue
        q = parse_qs(route.query)
        return onboarding_queue.approval_status(root, q["workspace"][0], q["intake"][0], q["job"][0])
    if route.path == "/api/workspaces":
        from supervisor.workspaces import catalog
        return catalog(root)
    if route.path == "/api/status":
        return browser_status(source, root)
    if route.path == "/api/department-prompts":
        from supervisor import department_prompts
        from local_service import read
        return department_prompts.view(read(profile_for(root), {}))
    if route.path == "/api/chat-history":
        from local_service import compatibility_status
        from dashboard_data import SnapshotReader
        profile = profile_for(root)
        return _serve_status(compatibility_status, root, profile, SnapshotReader)
    if route.path == "/api/snapshot":
        return snapshot(source, root)
    if route.path in ("/api/kpis", "/api/history", "/api/agency-leases") or route.path.startswith("/api/evidence/"):
        from local_service import compatibility_status
        compatibility = compatibility_status(root)
        if compatibility:
            return compatibility
    if route.path == "/api/kpis":
        from local_service import observation
        from kpi_projection import native_operations, operations, project
        q = parse_qs(route.query, keep_blank_values=True)
        cohort, scope = _select_scope(q)
        profile = profile_for(root)
        if not profile.exists():
            view = project([], [], [], {}, since=q.get("since", [None])[0], until=q.get("until", [None])[0],
                           dimensions=cohort, scope=scope)
            view.update(metrics=[], limitations=["Project is not prepared"])
        else:
            view = projection(profile).kpi_page(q.get("since", [None])[0], q.get("until", [None])[0],
                                                dimensions=cohort, scope=scope)
        if _default_profile(profile, scope, cohort):
            from local_service import read
            state_root = (profile.parent / read(profile, {})["state_dir"]).resolve()
            native = native_operations(state_root, q.get("since", [None])[0], q.get("until", [None])[0])
        else:
            native = None
        return operations(view, observation(root), native)
    if route.path == "/api/qa-runs":
        from supervisor import qa_activity
        from local_service import read
        profile = profile_for(root)
        cfg = read(profile, {})
        history = qa_activity.history(projection(profile), cfg, parse_qs(route.query).get("run", [None])[0])
        return dict(history, qa_recovery=qa_activity.preference(cfg, root)[1])
    if route.path == "/api/engineering-workflow":
        import engine_settings
        from supervisor.engineering_methods import METHODS
        return dict(engine_settings.workflow_view(settings_root(root)), methods=METHODS)
    if route.path == "/api/settings":
        from supervisor import qa_activity
        from local_service import read
        import engine_settings
        return dict(settings_view(settings_root(root), engine_settings),
                    qa_recovery=qa_activity.preference(read(profile_for(root), {}), root)[1])
    if route.path == "/api/codex-models":
        import codex_catalog
        return codex_catalog.visible_models()
    if route.path == "/api/catalog":
        import engine_settings
        return engine_settings.catalog(settings_root(root))
    if route.path == "/api/connections":
        from local_service import observation
        return clean(observation(root).get("connections", []))
    if route.path == "/api/agency-leases":
        return agency_leases(root)

    def include_discovered(locations, view):
        items = locations["discovered"]
        if route.query == "compact=1":
            items = [infrastructure.inspect_installation(installation)]
        for item in filter(None, items):
            if item["path"] == str(installation):
                for image in item["images"]:
                    if image["missing"]:
                        view["inventory"][image["platform"]].update(
                            status="error",
                            roles=[],
                            reason="Missing disk dependencies. Open the installation details above to see the required paths.",
                        )

    def redact_jobs(view, safe_detail, readiness):
        view["jobs"] = [
            dict(
                {k: clean(row.get(k)) for k in ("id", "action", "target", "state", "updated")},
                error=clean(safe_detail(json.loads(row["result"]).get("error", "Operation failed")))
                if row["state"] in ("failed", "interrupted")
                else None,
                steps=readiness.steps(installation, row["id"]),
            )
            for row in view.get("jobs", [])
        ]

    if route.path == "/api/infrastructure":
        from native_qa import console, readiness
        from supervisor import infrastructure
        host = readiness.host(root)
        locations = infrastructure.describe(source, root, scan=route.query != "compact=1")
        try:
            installation = native_root(root)
        except (ValueError, FileNotFoundError):
            return {**locations, "host": host, "configured": False, "revision": installation_revision(root), "instances": [],
                    "images": [], "jobs": [], "sources": [], "recipes": {}}
        view = console.snapshot(installation, owner=infrastructure.scope(root) if locations["shared"] else None)
        view["revision"] = infrastructure.governance.digest([locations["selection_revision"],view["revision"]])
        view.update(host=host, installation=str(installation), inventory=readiness.inventory(installation))
        include_discovered(locations, view)
        from native_qa.setup import safe_detail
        redact_jobs(view, safe_detail, readiness)
        return {**locations, "configured": True, **view}
    if route.path == "/api/history" or route.path.startswith("/api/evidence/"):
        from dashboard_data import SnapshotReader, CYCLE
        reader = projection(profile_for(root))
        if route.path == "/api/history":
            q = parse_qs(route.query)
            offset = int(q.get("offset", ["0"])[0])
            limit = int(q.get("limit", ["50"])[0])
            _check_pagination(offset, limit)
            return reader.history_page(offset, limit)
        cycle = route.path.rsplit("/", 1)[-1]
        if not CYCLE.fullmatch(cycle):
            raise ValueError("Invalid evidence ID")
        return reader.evidence_for(cycle)
    raise ValueError("Unknown endpoint")


def _validate_payload(data):
    if set(data) != {"action", "payload", "revision"} or not isinstance(data["payload"], dict):
        raise ValueError("Invalid infrastructure request")


def _require_profile(root, action, data):
    if profile_for(root) != root / "agency/profile/project.json" and action in (
        "submit",
        "clarify",
        "decision-options",
        "approve",
        "local-plan",
    ):
        if action != "submit" or not data.get("continue_onboarding") or not data.get("readiness_only"):
            raise ValueError("External profile is already prepared; use its existing planning workflow")


def _workflow_action(source, root, action, data):
    from supervisor import engineering_flow, workflow_design
    from local_service import dispatch, require_current_profile, read
    import engine_settings
    require_current_profile(root)
    if action == "workflow-draft":
        return workflow_design.propose(settings_root(root), data)
    if action == "workflow-save":
        if set(data) != {"team", "revision"}:
            raise ValueError("Expected reviewed workflow and revision")
        return engine_settings.update_workflow(settings_root(root), data["team"], data["revision"])
    profile = read(profile_for(root), {})
    if not profile:
        raise ValueError("Open the project waiting for a review decision")
    engineering_flow.decide(profile, data)
    return dispatch(source, "resume", {})


def mutate(source, root, action, data):
    from local_service import dispatch, require_current_profile
    if action in ("submit", "clarify", "decision-options", "approve", "local-plan", "pause", "resume", "stop", "release-check", "qa-request", "resolve-blocker",
                  "agency-lease-cancel", "qa-recovery", "owner-check", "settings", "provider-connections",
                  "connection-test", "catalog-refresh"):
        require_current_profile(root)
    if action == "queue-set-aside" and set(data) == {"intake_id"}:
        from supervisor import onboarding_queue
        return onboarding_queue.set_aside(root, data["intake_id"])
    if action == "queue-auto" and set(data) == {"intake_id", "enabled"}:
        from supervisor import onboarding_queue
        return onboarding_queue.set_auto(root, data["intake_id"], data["enabled"])
    if action == "queue-submit":
        from supervisor import onboarding_queue
        return onboarding_queue.submit(root, data)
    if action == "department-prompt":
        require_current_profile(root)
        from supervisor import department_prompts
        from local_service import read
        return department_prompts.save(read(profile_for(root), {}), data)
    if action in ("workflow-decision", "workflow-draft", "workflow-save"):
        return _workflow_action(source, root, action, data)
    if action == "owner-check":
        from supervisor import owner_checks
        from local_service import read
        return owner_checks.record(read(profile_for(root), {}), data)
    if action == "qa-recovery":
        from supervisor import qa_activity
        from local_service import read
        return qa_activity.configure(read(profile_for(root), {}), root, data)
    if action == "catalog-refresh":
        if data:
            raise ValueError("Unexpected catalog request")
        import engine_settings
        catalog = engine_settings.refresh_catalog(settings_root(root))
        return {"providers": len(catalog["providers"]), "state": "discovered"}
    if action == "connection-test":
        if set(data) != {"role"}:
            raise ValueError("Select a saved role")
        import engine_probe
        return engine_probe.start(settings_root(root), data["role"])
    if action == "agency-lease-cancel":
        return cancel_agency_lease(root, data)
    settings_actions = {
        "settings": ("settings", "update_settings", "Settings and revision required"),
        "provider-connections": ("registry", "update_connections", "Connection registry and revision required"),
    }
    if action in settings_actions:
        field, method, error = settings_actions[action]
        if set(data) != {field, "revision"}:
            raise ValueError(error)
        import engine_settings
        return getattr(engine_settings, method)(settings_root(root), data[field], data["revision"])
    if action == "infrastructure-installation":
        from supervisor import infrastructure
        return infrastructure.connect(root, data, source)
    if action == "infrastructure":
        _validate_payload(data)
        from native_qa import console
        import uuid
        try:
            from supervisor import infrastructure
            from supervisor.native_selection import selection_path, machine_selection
            from engine_settings import RevisionConflict
            token = infrastructure.revision(root)
            installation = native_root(root)
            rev = console.snapshot(installation)["revision"]
            if (token != infrastructure.revision(root) or
                    data["revision"] != infrastructure.governance.digest([token, rev])):
                raise RevisionConflict("Infrastructure changed. Refresh and try again.")
            owner = infrastructure.scope(root) if selection_path(root) == machine_selection(root) else None
            return console.execute(installation, data["action"], data["payload"], uuid.uuid4().hex,
                                   expected_revision=rev, owner=owner)
        except ValueError as exc:
            if str(exc).startswith("Infrastructure revision changed"):
                from engine_settings import RevisionConflict
                raise RevisionConflict(str(exc)) from exc
            raise
    if action not in ("submit", "clarify", "decision-options", "approve", "local-plan", "pause", "resume", "stop", "release-check", "qa-request", "resolve-blocker", "job"):
        raise ValueError("Unknown action")
    _require_profile(root, action, data)
    return dispatch(source, action, data)


def settings_view(root, module):
    import governance
    import agent_settings
    settings = module.read_settings(root)
    registry = module.connections(root)
    original = module._path(root)
    if not original.is_file():
        legacy = Path(root)
        if legacy.is_dir() or (not legacy.suffix and legacy.name != "project.json"):
            legacy = next((p for p in (legacy / "profile/project.json", legacy / "project.json")
                           if agent_settings.path_for(p).is_file()), legacy / "profile/project.json")
        original = agent_settings.path_for(legacy)
    conflicts = []
    if original.is_file():
        raw = json.loads(original.read_text(encoding="utf-8"))
        _, conflicts = agent_settings.migrate_areas(raw["areas"])
    return {"settings": settings, "revision": governance.digest(settings), **module.catalog(root),
            "role_labels": {key: value[0] for key, value in agent_settings.AREAS.items()},
            "migration_conflicts": conflicts,
            "connection_registry": registry, "connection_revision": governance.digest(registry)}


def native_root(root):
    from local_service import read
    from native_selection import selection_path
    location = read(selection_path(root), {}).get("root")
    if not location:
        raise ValueError("Configure a native QA installation for this project first")
    return Path(location).resolve(strict=True)


def installation_revision(root):
    from supervisor.infrastructure import revision
    return revision(root)


def asset(path):
    names = {"/": ("operations.html", "text/html; charset=utf-8"),
             "/app.js": ("app.js", "text/javascript; charset=utf-8"),
             "/operations.css": ("operations.css", "text/css; charset=utf-8"),
             "/dashboard.css": ("dashboard.css", "text/css; charset=utf-8")}
    if path in names:
        name, kind = names[path]
        return kind, (ROOT / "dashboard_static" / name).read_bytes()
