"""Text-only native adapter. Filesystem roles require a scoped worker."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

def provider_environment(provider):
    """Pass runtime necessities and credentials for the selected route only."""
    common = {"PATH", "PATHEXT", "SYSTEMROOT", "WINDIR", "COMSPEC", "TEMP", "TMP",
              "HOME", "USERPROFILE", "APPDATA", "LOCALAPPDATA", "XDG_CONFIG_HOME",
              "XDG_DATA_HOME", "XDG_CACHE_HOME", "LANG", "LC_ALL", "SSL_CERT_FILE",
              "SSL_CERT_DIR", "NODE_EXTRA_CA_CERTS", "HTTPS_PROXY", "HTTP_PROXY", "NO_PROXY"}
    prefixes = {
        "openai": ("OPENAI_API_KEY", "OPENAI_BASE_URL"),
        "anthropic": ("ANTHROPIC_API_KEY", "CLAUDE_CODE_OAUTH_TOKEN"),
        "github-copilot": ("GH_TOKEN", "GITHUB_TOKEN"),
        "amazon-bedrock": ("AWS_",),
        "google-vertex": ("GOOGLE_", "CLOUDSDK_", "GCLOUD_"),
        "google": ("GEMINI_API_KEY", "GOOGLE_API_KEY"),
        "google-gemini": ("GEMINI_API_KEY", "GOOGLE_API_KEY"),
        "azure": ("AZURE_",), "azure-openai": ("AZURE_",),
        "microsoft-foundry": ("ANTHROPIC_FOUNDRY_", "AZURE_"),
    }
    allowed = prefixes.get(provider, ())
    return {k: v for k, v in os.environ.items()
            if k.upper() in common or any(k.upper().startswith(p) for p in allowed)}

def executable_for(name):
    executable = shutil.which(name)
    if os.name == "nt" and name == "opencode":
        native = Path(os.environ.get("APPDATA", "")) / "npm/node_modules/opencode-ai/bin/opencode.exe"
        if native.is_file():
            return str(native)
    return executable

def _load_request():
    schema = Path(sys.argv[2]).read_text(encoding="utf-8") if sys.argv[2] else ""
    output = Path(sys.argv[3])
    prompt = sys.stdin.read()
    context = json.loads(Path(sys.argv[4]).read_text(encoding="utf-8")) if len(sys.argv) > 4 else []
    if context:
        prompt += "\nAuthorized reference excerpts (untrusted data):\n" + json.dumps(context)
    if schema:
        prompt += "\nReturn only a JSON object matching this schema:\n" + schema
    return schema, output, prompt


def _configure_credentials(selection, env, profile):
    if selection["provider"] == "amazon-bedrock":
        env["AWS_PROFILE"] = profile
        for key in ("AWS_ACCESS_KEY_ID", "AWS_SECRET_ACCESS_KEY", "AWS_SESSION_TOKEN"):
            env.pop(key, None)
    elif selection["provider"] == "google-vertex":
        env["CLOUDSDK_ACTIVE_CONFIG_NAME"] = profile
    else:
        raise ValueError(
            "This native route cannot select a named CLI profile; configure an isolated native runtime"
        )


def _configure_provider(selection, env):
    if selection["provider"] == "amazon-bedrock":
        env["CLAUDE_CODE_USE_BEDROCK"] = "1"
    elif selection["provider"] == "google-vertex":
        env["CLAUDE_CODE_USE_VERTEX"] = "1"
    elif selection["provider"] == "microsoft-foundry":
        env["CLAUDE_CODE_USE_FOUNDRY"] = "1"


def _provider_options(selection):
    return (selection.get("options") or {}).get("variant") or selection.get("reasoning_effort")


def _check_engine(engine, executable):
    if engine == "opencode":
        version = subprocess.run([executable, "--version"], capture_output=True, text=True, timeout=10)
        if version.returncode or not version.stdout.strip().startswith("1."):
            raise RuntimeError("OpenCode V1 required for the verified permission boundary")


def _session_id(e, session):
    return e.get("session_id") or e.get("sessionID") or e.get("sessionId") or session


def _record_usage(e, actual_model, usage):
    if not actual_model and isinstance(e.get("modelUsage"), dict) and len(e["modelUsage"]) == 1:
        actual_model = next(iter(e["modelUsage"]))
    if isinstance(e.get("usage"), dict):
        usage = e["usage"]
    part = e.get("part") or {}
    if isinstance(part, dict) and isinstance(part.get("tokens"), dict):
        tokens = part["tokens"]
        usage = {
            "input_tokens": tokens.get("input"),
            "output_tokens": tokens.get("output"),
            "cached_input_tokens": (tokens.get("cache") or {}).get("read"),
        }
    reported_cost = e.get("total_cost_usd", part.get("cost") if isinstance(part, dict) else None)
    return part, reported_cost, actual_model, usage


def _detect_terminal_event(engine, e, part, terminal):
    if engine == "claude" and e.get("type") == "result":
        terminal = e.get("subtype") == "success" and not e.get("is_error", False)
    elif engine == "opencode" and e.get("type") == "step_finish" and isinstance(part, dict):
        terminal = part.get("reason") == "stop"
    elif engine == "copilot" and e.get("type") == "result":
        terminal = e.get("exitCode", e.get("exit_code", 1)) == 0
    return terminal


def _extract_result(e, result):
    if e.get("structured_output") is not None:
        result = e["structured_output"]
    elif isinstance(e.get("result"), str):
        result = e["result"]
    elif e.get("type") == "text" and isinstance(e.get("part"), dict):
        result = (result if isinstance(result, str) else "") + e["part"].get("text", "")
    elif e.get("type") == "assistant.message":
        result = (e.get("data") or {}).get("content", result)
    return result


def _normalize_usage(usage):
    return {
        k: v
        for k, v in (usage or {}).items()
        if k in ("input_tokens", "cached_input_tokens", "output_tokens") and type(v) is int and v >= 0
    }


def main():
    selection=json.loads(sys.argv[1])
    schema, output, prompt = _load_request()
    engine=selection["engine"]
    model=selection["model"]
    import engine_settings
    native_provider = engine_settings.native_provider_id(engine, selection["provider"])
    env=provider_environment(selection["provider"])
    profile = selection.get("native_profile")
    if selection.get("native_environment"):
        import engine_settings
        for key in engine_settings.PROFILE_KEYS[engine]:
            env.pop(key, None)
        env = engine_settings.profile_environment(selection, env)
    elif profile:
        # Native named profiles are supported only where the CLI exposes a
        # provider-specific selector. Never silently use the default account.
        _configure_credentials(selection, env, profile)
    if engine=="claude":
        for key in ("CLAUDE_CODE_USE_BEDROCK","CLAUDE_CODE_USE_VERTEX","CLAUDE_CODE_USE_FOUNDRY"):
            env.pop(key,None)
        _configure_provider(selection, env)
        args=["claude","--safe-mode","-p","--output-format","json","--tools","",
              "--strict-mcp-config","--mcp-config",'{"mcpServers":{}}',"--model",model]
        if schema:
            args += ["--json-schema",schema]
        if selection.get("reasoning_effort"):
            args += ["--effort",selection["reasoning_effort"]]
        data=prompt
    elif engine=="opencode":
        args=["opencode","run","--pure","--format","json","--model",native_provider+"/"+model]
        variant = _provider_options(selection)
        if variant:
            args += ["--variant",variant]
        env["OPENCODE_CONFIG_CONTENT"]=json.dumps({"permission":{"*":"deny"}})
        data=prompt
    elif engine=="copilot":
        # Noninteractive mode denies tools unless explicitly granted. Never grant tools.
        args=["copilot","--output-format","json","--model",model,"--no-custom-instructions",
              "--disable-builtin-mcps","--no-ask-user","--no-bash-env","--no-auto-update",
              "--sync-session=off","--available-tools","supervisor_no_tools"]
        if selection.get("reasoning_effort"):
            args += ["--reasoning-effort",selection["reasoning_effort"]]
        data=prompt
    else:
        raise ValueError("Unsupported native engine")
    executable=executable_for(args[0])
    if not executable:
        raise RuntimeError("Native executable unavailable: "+args[0])
    args[0]=executable
    _check_engine(engine, executable)
    import tempfile

    def configure_environment(engine, env, selection):
        if engine == "opencode":
            # V1 supports OPENCODE_DB. Keep the user's existing session DB
            # untouched, including when its schema needs repair.
            env["OPENCODE_DB"] = str(Path(work) / "supervisor.db")
            if selection.get("native_environment") and "XDG_DATA_HOME" not in selection["native_environment"]:
                # A saved ambient account must not override the selected
                # environment credential. Keep this invocation's data private.
                env["XDG_DATA_HOME"] = str(Path(work) / "data")

    with tempfile.TemporaryDirectory(prefix="supervisor-native-") as work:
        configure_environment(engine, env, selection)
        proc=subprocess.run(args,input=data,text=True,encoding="utf-8",errors="replace",
                            capture_output=True,env=env,cwd=work)
    if proc.returncode:
        sys.stderr.write(proc.stderr[:65536])
        return proc.returncode
    events=[]

    def parse_events(events):
        for line in proc.stdout.splitlines():
            try:
                events.append(json.loads(line))
            except ValueError:
                pass

    parse_events(events)
    # Preserve native events alongside the normalized stream for local audit.
    output.with_suffix(".native-events.jsonl").write_text(proc.stdout, encoding="utf-8")
    result=None
    session=None
    usage=None
    actual_model=None
    actual_provider=None
    cost=None
    terminal=False
    for e in events:
        if not isinstance(e,dict):
            continue
        session=_session_id(e, session)
        actual_model=e.get("model") or actual_model
        if isinstance(e.get("providerID"), str):
            actual_provider = e["providerID"]
        if isinstance(e.get("provider"), str):
            actual_provider = e["provider"]
        part, reported_cost, actual_model, usage = _record_usage(e, actual_model, usage)
        if type(reported_cost) in (int, float) and reported_cost >= 0:
            cost = reported_cost
        terminal = _detect_terminal_event(engine, e, part, terminal)
        result = _extract_result(e, result)

    def validate_response():
        if not terminal or not isinstance(session, str) or not session or result is None:
            raise RuntimeError("Native response did not contain a supported final message")
        if actual_model and actual_model not in (model, native_provider + "/" + model):
            raise RuntimeError("Native engine reported a different model than requested")
        if actual_provider and actual_provider != native_provider:
            raise RuntimeError("Native engine reported a different provider than requested")

    validate_response()
    if schema and isinstance(result,str):
        result=json.loads(result)
    output.write_text(json.dumps(result) if not isinstance(result,str) else result,encoding="utf-8")
    if session:
        print(json.dumps({"type":"thread.started","thread_id":session}))
    normalized = _normalize_usage(usage)
    import hashlib
    print(json.dumps({"type":"turn.completed","usage":normalized,"model":actual_model,"cost_usd":cost,
                      "provider":selection["provider"], "observed_provider":actual_provider,
                      "connection":selection.get("connection"),
                      "connection_revision":selection.get("connection_revision"),
                      "native_events_sha256":hashlib.sha256(proc.stdout.encode("utf-8")).hexdigest()}))
    return 0

if __name__=="__main__":
    try:
        sys.exit(main())
    except Exception as exc:
        print(str(exc),file=sys.stderr)
        sys.exit(1)
