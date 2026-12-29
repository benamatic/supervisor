"""Operator-owned, revisioned native engine selection."""
import json
import re
from pathlib import Path

import agent_settings
import governance

ROLES = tuple(agent_settings.AREAS)
ENGINES = ("codex", "claude", "opencode", "copilot")
EFFORTS_BY_ENGINE = {
    "codex": agent_settings.EFFORTS,
    "claude": ("low", "medium", "high", "max"),
    "opencode": ("low", "medium", "high", "max"),
    "copilot": ("none", "minimal", "low", "medium", "high", "xhigh", "max"),
}
class RevisionConflict(ValueError):
    pass
PROVIDERS = {
    "openai": ("codex", "opencode"), "anthropic": ("claude", "opencode"),
    "github-copilot": ("copilot", "opencode"), "amazon-bedrock": ("claude", "opencode"),
    "google": ("opencode",), "google-vertex": ("claude", "opencode"),
    "azure": ("opencode",), "microsoft-foundry": ("claude", "opencode"),
    "azure-openai": ("opencode",), "google-gemini": ("opencode",),
}

def native_provider_id(engine, provider):
    if engine == "opencode":
        return {"google-gemini": "google", "azure-openai": "azure",
                "microsoft-foundry": "azure"}.get(provider, provider)
    return provider

# Named profiles may reference operator-provided environment variables. Only
# native configuration keys are accepted, and values are variable names.
PROFILE_KEYS = {
    "codex": {"CODEX_HOME"},
    "claude": {"ANTHROPIC_API_KEY", "CLAUDE_CODE_OAUTH_TOKEN", "AWS_PROFILE", "AWS_REGION",
               "GOOGLE_CLOUD_PROJECT", "GOOGLE_APPLICATION_CREDENTIALS", "CLOUD_ML_REGION", "ANTHROPIC_VERTEX_PROJECT_ID",
               "ANTHROPIC_FOUNDRY_RESOURCE", "ANTHROPIC_FOUNDRY_API_KEY"},
    "copilot": {"GH_TOKEN", "GITHUB_TOKEN"},
    "opencode": {"OPENAI_API_KEY", "ANTHROPIC_API_KEY", "GEMINI_API_KEY", "GOOGLE_API_KEY",
                 "GOOGLE_CLOUD_PROJECT", "GOOGLE_CLOUD_LOCATION", "GOOGLE_APPLICATION_CREDENTIALS",
                 "AWS_PROFILE", "AWS_REGION", "AWS_BEARER_TOKEN_BEDROCK", "AZURE_API_KEY",
                 "AZURE_RESOURCE_NAME", "XDG_DATA_HOME"},
}

def catalog(root=None):
    discovered = {}
    if root is not None:
        path = _path(root).with_name("opencode-catalog.json")
        if path.is_file():
            discovered = json.loads(path.read_text(encoding="utf-8"))
    providers = dict(PROVIDERS)
    for provider in discovered:
        providers[provider] = tuple(dict.fromkeys((*providers.get(provider, ()), "opencode")))
    conflicts = []
    if root is not None and _path(root).is_file():
        raw = json.loads(_path(root).read_text(encoding="utf-8"))
        _, conflicts = agent_settings.migrate_areas(raw.get("areas", {}))
    return {"role_migration_conflicts": conflicts, "engines": list(ENGINES), "providers": [
        {"id": p, "engines": list(e), "discovered_models": discovered.get(p, [])} for p,e in providers.items()],
        "roles": list(ROLES), "efforts": list(agent_settings.EFFORTS), "efforts_by_engine": EFFORTS_BY_ENGINE}


def refresh_catalog(root):
    import subprocess
    import tempfile
    import os
    from native_bridge import executable_for
    executable = executable_for("opencode")
    if not executable:
        raise ValueError("Install OpenCode to discover its local model catalog")
    try:
        with tempfile.TemporaryDirectory(prefix="supervisor-catalog-") as folder:
            env = os.environ.copy()
            env["OPENCODE_DB"] = str(Path(folder) / "catalog.db")
            result = subprocess.run([executable, "models", "--pure"], capture_output=True, text=True,
                                    encoding="utf-8", errors="replace", timeout=20, env=env,
                                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise ValueError("OpenCode catalog discovery failed; check the local installation") from exc
    if result.returncode:
        raise ValueError("OpenCode catalog discovery failed; check its local database and native configuration")
    models = {}
    for line in result.stdout.splitlines()[:10000]:
        match = re.fullmatch(r"([a-zA-Z0-9][a-zA-Z0-9_.-]{0,80})/([a-zA-Z0-9][a-zA-Z0-9_./:-]{0,160})", line.strip())
        if match:
            models.setdefault(match[1], []).append(match[2])
    if not models:
        raise ValueError("OpenCode returned no compatible catalog entries")
    governance.atomic(_path(root).with_name("opencode-catalog.json"), models)
    return catalog(root)

def machine_root(root):
    """Only Supervisor-managed controls share settings under the current OS account."""
    import os
    base = Path(os.environ.get("LOCALAPPDATA", Path.home() / ".local/share")).resolve() / "Supervisor"
    path = Path(root).resolve()
    return base / "engine" if path.is_relative_to(base / "projects") else None


def initialize(control, previous):
    """Seed once from the active dashboard. Leave original files and other projects alone."""
    import tempfile
    from native_qa.locking import try_lock
    target = machine_root(control)
    if not target or target.exists():
        return
    target.parent.mkdir(parents=True, exist_ok=True)
    lock = try_lock(target.parent / "engine-init.lock")
    if not lock:
        return
    with lock:
        if target.exists():
            return
        source = _local_path(previous)
        with tempfile.TemporaryDirectory(dir=target.parent) as tmp:
            stage = Path(tmp) / "engine"
            stage.mkdir()
            for name in ("opencode-catalog.json", "provider-connections.json", "engine-settings.json", "engineering-team.json"):
                file = source.with_name(name)
                if file.is_file():
                    governance.atomic(stage / name, json.loads(file.read_text(encoding="utf-8")))
            if not source.exists():
                governance.atomic(stage / source.name, _legacy(previous))
            read_settings(stage)
            connections(stage)
            stage.rename(target)


def _path(root):
    return _local_path(machine_root(root) or root)


def _local_path(root):
    p = Path(root).resolve()
    if p.name == "project.json" and p.parent.name == "profile":
        p = p.parent.parent
    elif p.name == "project.json":
        p = p.parent
    return p / "engine-settings.json"

def connections(root):
    path = _path(root).with_name("provider-connections.json")
    if not path.exists():
        return {"version": 1, "connections": {}}
    return validate_connections(json.loads(path.read_text(encoding="utf-8")), root)

def named_selector(value):
    return isinstance(value, str) and re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_.-]{0,79}", value)


def supported_route(engine, provider, discovered=None):
    if provider in PROVIDERS:
        return engine in PROVIDERS[provider]
    return engine == "opencode" and (discovered is None or provider in discovered)


def _validate_environment(environment, engine):
    if (
        not isinstance(environment, dict)
        or not environment
        or set(environment) - PROFILE_KEYS[engine]
        or any(
            not isinstance(v, str) or not re.fullmatch(r"[A-Z][A-Z0-9_]{0,127}", v)
            for v in environment.values()
        )
    ):
        raise ValueError("Invalid native environment references")


def validate_connections(value, root=None):
    if not isinstance(value, dict) or set(value) != {"version", "connections"} or value["version"] != 1:
        raise ValueError("Unsupported connection registry")
    if not isinstance(value["connections"], dict):
        raise ValueError("Invalid connection registry")
    discovered = {p["id"] for p in catalog(root)["providers"]} if root and value["connections"] else set(PROVIDERS)
    for name, item in value["connections"].items():
        if not named_selector(name):
            raise ValueError("Invalid connection name")
        if not isinstance(item, dict) or set(item) not in ({"engine", "provider", "native_profile"},
                                                            {"engine", "provider", "native_profile", "environment"}):
            raise ValueError("Connection requires engine, provider and native profile")
        engine, provider, profile = (item[k] for k in ("engine", "provider", "native_profile"))
        if not isinstance(engine, str) or not isinstance(provider, str):
            raise ValueError("Invalid native connection route")
        if not supported_route(engine, provider, discovered):
            raise ValueError("Unsupported connection route")
        if not named_selector(profile):
            raise ValueError("Invalid native profile")
        environment = item.get("environment")
        if environment is not None:
            _validate_environment(environment, engine)
            required = {
                ("codex", "openai"): ({"CODEX_HOME"},),
                ("claude", "anthropic"): ({"ANTHROPIC_API_KEY", "CLAUDE_CODE_OAUTH_TOKEN"},),
                ("copilot", "github-copilot"): ({"GH_TOKEN", "GITHUB_TOKEN"},),
                ("opencode", "openai"): ({"OPENAI_API_KEY"},),
                ("opencode", "anthropic"): ({"ANTHROPIC_API_KEY"},),
                ("opencode", "google"): ({"GEMINI_API_KEY", "GOOGLE_API_KEY"},),
                ("opencode", "google-gemini"): ({"GEMINI_API_KEY", "GOOGLE_API_KEY"},),
                ("claude", "amazon-bedrock"): ({"AWS_PROFILE"}, {"AWS_REGION"}),
                ("opencode", "amazon-bedrock"): ({"AWS_PROFILE", "AWS_BEARER_TOKEN_BEDROCK"}, {"AWS_REGION"}),
                ("claude", "google-vertex"): ({"GOOGLE_APPLICATION_CREDENTIALS"}, {"ANTHROPIC_VERTEX_PROJECT_ID"}, {"CLOUD_ML_REGION"}),
                ("opencode", "google-vertex"): ({"GOOGLE_APPLICATION_CREDENTIALS"}, {"GOOGLE_CLOUD_PROJECT"}, {"GOOGLE_CLOUD_LOCATION"}),
                ("claude", "microsoft-foundry"): ({"ANTHROPIC_FOUNDRY_RESOURCE"}, {"ANTHROPIC_FOUNDRY_API_KEY"}),
                ("opencode", "azure"): ({"AZURE_API_KEY"}, {"AZURE_RESOURCE_NAME"}),
                ("opencode", "azure-openai"): ({"AZURE_API_KEY"}, {"AZURE_RESOURCE_NAME"}),
                ("opencode", "microsoft-foundry"): ({"AZURE_API_KEY"}, {"AZURE_RESOURCE_NAME"}),
            }.get((engine, provider))
            native_opencode_home = engine == "opencode" and "XDG_DATA_HOME" in environment
            if not native_opencode_home and (required is None or any(not set(environment).intersection(group) for group in required)):
                raise ValueError("Native environment does not identify the selected provider account")
        elif provider not in ("amazon-bedrock", "google-vertex"):
            raise ValueError("This native route does not expose a supported named profile selector")
    return value

def update_connections(root, value, expected_revision):
    from native_qa.locking import try_lock
    path = _path(root).with_name("provider-connections.json")
    path.parent.mkdir(parents=True, exist_ok=True)
    lock = try_lock(path.with_suffix(".lock"))
    if lock is None:
        raise RevisionConflict("Connections are being updated")
    try:
        if governance.digest(connections(root)) != expected_revision:
            raise RevisionConflict("Connection revision changed")
        value = validate_connections(value, root)
        governance.atomic(path, value)
        return {"registry": value, "revision": governance.digest(value)}
    finally:
        lock.close()

def _connection(root, preset):
    if not preset.get("connection"):
        return None
    item = connections(root)["connections"].get(preset["connection"])
    if not item or any(item[k] != preset[k] for k in ("engine", "provider")):
        raise ValueError("Selected named connection is missing or has a different route")
    return item

def _preset(p):
    if not isinstance(p, dict) or set(p) - {"engine","provider","model","reasoning_effort","connection","options"}:
        raise ValueError("Invalid engine preset")
    engine, provider, model = (p.get(k) for k in ("engine","provider","model"))
    if engine not in ENGINES or not isinstance(provider,str) or not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_.-]{0,80}",provider):
        raise ValueError("Invalid engine or provider")
    if not supported_route(engine, provider):
        raise ValueError("Unsupported engine/provider route")
    if not isinstance(model,str) or model.lower() == "auto" or not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_./:-]{0,160}",model):
        raise ValueError("Explicit native model ID required")
    effort=p.get("reasoning_effort")
    if effort is not None and effort not in EFFORTS_BY_ENGINE[engine]:
        raise ValueError("Reasoning effort is unsupported by the selected engine")
    result = {"engine":engine,"provider":provider,"model":model,"reasoning_effort":effort}
    if "connection" in p:
        if not named_selector(p["connection"]):
            raise ValueError("Invalid named connection")
        result["connection"] = p["connection"]
    if "options" in p:
        options = p["options"]
        if not isinstance(options, dict) or set(options) - {"variant"}:
            raise ValueError("Unsupported native options")
        if options and (engine != "opencode" or not isinstance(options.get("variant"), str)
                        or not re.fullmatch(r"[a-zA-Z0-9_.-]{1,64}", options["variant"])):
            raise ValueError("Invalid OpenCode variant")
        if options:
            result["options"] = dict(options)
    return result

def validate(s):
    if not isinstance(s,dict) or set(s) != {"default","areas"} or not isinstance(s["areas"],dict):
        raise ValueError("Expected default and role overrides")
    areas, _ = agent_settings.migrate_areas(s["areas"])
    return {"default":_preset(s["default"]),"areas":{k:_preset(v) for k,v in areas.items()}}

def read_settings(root):
    p=_path(root)
    if p.exists():
        return validate(json.loads(p.read_text(encoding="utf-8")))
    return _legacy(machine_root(root) or root)


def _legacy(root):
    legacy=Path(root)
    if legacy.is_dir() or (not legacy.suffix and legacy.name != "project.json"):
        legacy=next((p for p in (legacy/"profile"/"project.json",legacy/"project.json")
                     if agent_settings.path_for(p).exists()), legacy/"profile"/"project.json")
    old=agent_settings.load(legacy)
    def migrate(v):
        return {"engine":"codex","provider":"openai",**v}
    return {"default":migrate(old["default"]),"areas":{k:migrate(v) for k,v in old["areas"].items()}}

def workflow_view(root):
    from supervisor.engineering_plan import DEFAULT_TEAM, validate_team
    from supervisor.project_contract import read_json
    settings = read_settings(root)
    path = _path(root).with_name("engineering-team.json")
    team = validate_team(read_json(path)) if path.exists() else DEFAULT_TEAM
    preset = settings["areas"].get("engineering", settings["default"])
    return {"team": team, "revision": governance.digest(team), "model": preset["model"]}


def update_workflow(root, team, expected_revision):
    from native_qa.locking import try_lock
    from supervisor.engineering_plan import validate_team
    path = _path(root)
    path.parent.mkdir(parents=True, exist_ok=True)
    lock = try_lock(path.with_suffix(".lock"))
    if lock is None:
        raise RevisionConflict("Settings are being updated. Retry when the save finishes.")
    with lock:
        if workflow_view(root)["revision"] != expected_revision:
            raise RevisionConflict("The saved workflow changed. Compare with the latest version before saving.")
        governance.atomic(path.with_name("engineering-team.json"), validate_team(team))
        return {"state": "saved", "revision": governance.digest(team)}


def update_settings(root,payload,expected_revision):
    from native_qa.locking import try_lock
    path = _path(root)
    path.parent.mkdir(parents=True, exist_ok=True)
    lock = try_lock(path.with_suffix(".lock"))
    if lock is None:
        raise RevisionConflict("Settings are being updated; reload before saving")
    try:
        current=read_settings(root)
        if governance.digest(current) != expected_revision:
            raise RevisionConflict("Settings revision changed; reload before saving")
        value=validate(payload.get("settings",payload))
        discovered = {p["id"] for p in catalog(root)["providers"]}
        for preset in [value["default"], *value["areas"].values()]:
            _connection(root, preset)
            if preset["provider"] not in discovered:
                raise ValueError("Discover the installed OpenCode provider before selecting it")
        governance.atomic(path,value)
        return {"settings":value,"revision":governance.digest(value),**catalog(root)}
    finally:
        lock.close()

def resolve(root, role=None, *, settings=None):
    s = settings if settings is not None else read_settings(root)
    area=agent_settings.PHASE_AREAS.get(role,role)
    preset = s["areas"].get(area,s["default"])
    connection = _connection(root, preset)
    return {**preset, **({"native_profile": connection["native_profile"],
                          **({"native_environment": connection["environment"]} if "environment" in connection else {}),
                          "connection_revision": governance.digest(connection)} if connection else {})}


def profile_environment(selection, base):
    """Resolve only explicitly named native variables, without recording values."""
    import os
    result = dict(base)
    refs = selection.get("native_environment") or {}
    for key, variable in refs.items():
        if not os.environ.get(variable):
            raise ValueError("Native connection environment variable is missing: " + variable)
        result[key] = os.environ[variable]
    for key in ("CODEX_HOME", "XDG_DATA_HOME", "GOOGLE_APPLICATION_CREDENTIALS"):
        if key in refs and not (Path(result[key]).is_absolute() and Path(result[key]).exists()):
            raise ValueError("Native connection path is unavailable: " + key)
    return result
