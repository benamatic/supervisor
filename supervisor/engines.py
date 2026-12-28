"""Native role command construction. Protected work remains on the Codex worker
until an equivalent native isolation boundary is available."""
import json
import sys
from pathlib import Path
import codex_access
import engine_settings

def settings_root(cfg):
    if isinstance(cfg, (str, Path)):
        p=Path(cfg).resolve()
    else:
        for key in ("_config_path", "state_dir", "state_root"):
            if cfg.get(key):
                shared = engine_settings.machine_root(cfg[key])
                if shared:
                    return shared
        if cfg.get("engine_settings_root"):
            return Path(cfg["engine_settings_root"]).resolve()
        p=Path(cfg.get("_config_path") or cfg.get("state_root") or ".").resolve()
    if p.name == "project.json" and p.parent.name == "profile":
        return p.parent.parent
    if p.name == "project.json":
        return p.parent
    return p

def build_command(cfg, role, workspace, schema_path, output_path, *, writable=False,
                  references=None, cycle_dir=None, settings_root=None):
    root=settings_root if settings_root is not None else globals()["settings_root"](cfg)
    selected=cfg.get("_engine_selection") or engine_settings.resolve(root,role)
    if selected["engine"] == "codex":
        import shutil
        executable = cfg.get("codex") or [shutil.which("codex")]
        if not executable[0]:
            raise RuntimeError("Codex CLI is unavailable for the selected role")
        cfg = dict(cfg, codex=executable)
        preset={k:selected[k] for k in ("model","reasoning_effort")}
        return codex_access.command(cfg,workspace,writable=writable,references=references,
                                    cycle_dir=cycle_dir,preset=preset) + [
            "--skip-git-repo-check","-C",str(workspace),"--output-schema",str(schema_path),
            "--output-last-message",str(output_path),"-"]
    if writable:
        raise RuntimeError("Selected engine requires protected scoped worker isolation for filesystem writes")
    context = list(cfg.get("_planning_context", []))
    if cfg.get("_role_scope"):
        from native_proposal import collect_context
        context.extend({"path": row["path"], "text": row["content"]}
                       for row in collect_context(workspace, cfg["_role_scope"]))
    boundary = codex_access.reference_boundary(cfg)
    budget = 512 * 1024
    for value in references or ():
        raw = Path(value)
        if not raw.is_absolute() or not raw.is_file():
            raise ValueError("Required native reference is missing or is not an absolute file: " + str(raw))
        path = raw.resolve()
        parts = {part.lower() for part in path.parts}
        if parts & (codex_access.SENSITIVE_REFERENCE_PARTS | codex_access.RESTRICTED_EVIDENCE_PARTS):
            raise ValueError("Required native reference is sensitive: " + str(path))
        if path.suffix.lower() not in codex_access.REFERENCE_FORMATS:
            raise ValueError("Required native reference has an unsupported format: " + str(path))
        if not any(codex_access.reference_location(path, boundary, cycle_dir)):
            raise ValueError("Required native reference is outside the authorized boundary: " + str(path))
        with path.open("rb") as stream:
            data = stream.read(budget + 1)
        if len(data) > budget:
            raise ValueError("Required native references exceed the context budget")
        context.append({"path": str(path), "text": data.decode("utf-8")})
        budget -= len(data)
    context_path = Path(output_path).with_suffix(".context.json")
    context_path.write_text(json.dumps(context), encoding="utf-8")
    return [sys.executable,"-B",str(Path(__file__).with_name("native_bridge.py")),
            json.dumps(selected),str(schema_path or ""),str(output_path),str(context_path)]

def parse_result(events, selection=None, *, observed=None):
    measured = dict(observed if observed is not None else codex_access.event_summary(events))
    ids = measured.pop("agents")
    measured["usage"] = measured["usage"] or None
    return {**measured, "agent_id": next(iter(ids)) if len(ids) == 1 else None, "selection": selection}


def tool_version(selection, cfg=None):
    import shutil
    from native_bridge import executable_for
    executable = ((cfg or {}).get("codex") or [None])[0] if selection["engine"] == "codex" else None
    executable = (shutil.which(executable) if executable else None) or executable_for(selection["engine"])
    if not executable:
        return None
    try:
        stat = Path(executable).stat()
        return _version(executable, stat.st_mtime_ns, stat.st_size)
    except OSError:
        return None


from functools import lru_cache


@lru_cache(maxsize=32)
def _version(executable, mtime, size):
    import subprocess
    try:
        result = subprocess.run([executable, "--version"], capture_output=True, text=True,
                                encoding="utf-8", errors="replace", timeout=10)
        return result.stdout.strip()[:128] if result.returncode == 0 else None
    except (OSError, subprocess.TimeoutExpired):
        return None

def readiness(settings_root, role=None, *, probe=False):
    from native_bridge import executable_for
    s=engine_settings.resolve(settings_root,role)
    exe=executable_for(s["engine"])
    verified = False
    if exe and s["engine"] == "codex" and probe:
        import subprocess
        try:
            verified = subprocess.run([exe, "login", "status"], capture_output=True, timeout=15).returncode == 0
        except (OSError, subprocess.TimeoutExpired):
            pass
    root = Path(settings_root)
    if root.name == "project.json":
        root = globals()["settings_root"](root)
    folder = root / "connection-jobs"
    if exe and folder.is_dir() and not (probe and s["engine"] == "codex"):
        for file in sorted(folder.glob("*.json"), key=lambda p:p.stat().st_mtime, reverse=True):
            try:
                row = json.loads(file.read_text(encoding="utf-8"))
                if (row.get("selection") == s and row.get("tool_version")
                        and row["tool_version"] == tool_version(s)
                        and row.get("state") in ("passed", "failed")):
                    verified = row["state"] == "passed"
                    break
            except (OSError, ValueError):
                continue
    return {"selection":s,"executable":bool(exe),"ready":bool(exe and verified),
            "blocker":None if exe and verified else
            ("Install the selected native CLI" if not exe else "Authenticate the selected provider and run a connection test")}

def planning_request(cfg,role,work,output,prompt,*,schema_path=None,should_stop=lambda:False,timeout=300):
    from runner import run_owned
    import tempfile
    import subprocess
    with tempfile.TemporaryDirectory(prefix="supervisor-role-") as d:
        p=Path(d)
        selection = cfg.get("_engine_selection") or engine_settings.resolve(settings_root(cfg),role)
        cfg = dict(cfg, _engine_selection=selection)
        if selection["engine"] != "codex":
            # Intake creates these files in its disposable workspace. Native
            # text-only roles receive their contents without filesystem tools.
            files = sorted({*Path(work).glob("intake-*.txt"),
                            *(Path(work) / name for name in
                              ("context.json", "source-inventory.json", "authoritative-requirements.json"))})
            context, size = [], 0
            for file in files:
                if not file.is_file() or file.is_symlink():
                    continue
                data = file.read_bytes()
                size += len(data)
                if size > 512 * 1024:
                    raise ValueError("Native intake context exceeds 512 KiB; provide a smaller authoritative brief")
                context.append({"path": file.name, "text": data.decode("utf-8")})
            cfg = dict(cfg, _planning_context=context)
        argv=build_command(cfg,role,work,schema_path,output)
        if selection["engine"]=="codex" and schema_path is None:
            argv=argv[:argv.index("--skip-git-repo-check")] + [
                "--skip-git-repo-check","--output-last-message",str(output),"-"]
        (p/"in").write_text(prompt,encoding="utf-8")
        env = engine_settings.profile_environment(selection, __import__("os").environ) if selection["engine"] == "codex" else None
        code=run_owned(argv,cwd=Path(work),stdin_path=p/"in",stdout_path=p/"out",stderr_path=p/"err",
                       env=env,should_stop=should_stop,timeout=timeout)
        if code:
            raise codex_access.PlanningInvocationError(code,(p/"err").read_text(encoding="utf-8",errors="replace")[:65536])
        measured = parse_result(p/"out", selection)
        if not measured["terminal"]:
            raise ValueError("Planning engine returned without a terminal event")
        import agency
        try:
            agency.parse_events(p/"out")
        except (agency.AgencyError, OSError, UnicodeError) as exc:
            raise ValueError("Planning event protocol failure: " + str(exc)) from exc
        return measured
