"""Bounded independent execution-resource readiness through the QA boundary."""
import json
import os
from pathlib import Path
import time
import uuid

import governance as gov
import isolated_worker
import project_runner
import project_scratch
from inventory import sha, verify_inventory

_cache = {}
_reports = {}


def probe(cfg, *, force=False):
    qa = cfg.get("project_qa") or {}
    try:
        tools = project_runner.system_tools(cfg)
        root = project_scratch.root_for(cfg)
        runtime = project_runner.runtime(cfg)
        toolchains = [Path(t["root"]) for t in cfg["execution_worker"].get("toolchains", [])]
        for group in ("validation_commands", "test_commands"):
            for argv in cfg.get(group, []):
                project_runner.executable(runtime, argv[0], toolchains, tools)
        for item in qa.get("read_roots", []):
            verify_inventory(item["path"], item["manifest"], item["sha256"])
        for item in cfg.get("locked_dependencies", []):
            verify_inventory(item["cache"], item["cache_manifest"], item["cache_sha256"])
        if cfg.get("npm_dependencies"):
            item = cfg["npm_dependencies"]
            verify_inventory(item["path"], item["manifest"], item["sha256"])
        identity = gov.digest([project_runner.check_configuration(cfg),
                               [(str(p), sha(p)) for p in tools]])
    except (OSError, ValueError, KeyError) as exc:
        return "Execution resource prerequisite: " + str(exc)[:1000]
    if not (force or qa.get("scratch_root") or qa.get("system_tools") or qa.get("command_probes")):
        return None
    probes = [[str(p), *item.get("probe_args", ["--version"])]
              for p, item in zip(tools, qa.get("system_tools", []))]
    overrides = qa.get("command_probes", {})
    command_names = {argv[0] for group in ("validation_commands", "test_commands") for argv in cfg.get(group, [])}
    if (not isinstance(overrides, dict) or set(overrides) - command_names
            or any(not isinstance(args, list) or any(not isinstance(arg, str) or "\0" in arg for arg in args)
                   for args in overrides.values())):
        return "Execution resource prerequisite: invalid command_probes"
    seen = {str(p).casefold() for p in tools}
    for name in sorted(command_names):
        program = project_runner.executable(runtime, name, toolchains, tools)
        key = str(program).casefold()
        if key not in seen and program != runtime / "python.exe":
            probes.append([str(program), *overrides.get(name, ["--version"])])
            seen.add(key)
    state = Path(cfg["state_dir"])
    receipt = state / "execution-readiness" / (identity + ".json")
    if receipt.is_file():
        try:
            saved = json.loads(receipt.read_text(encoding="utf-8"))
            log = Path(saved["evidence"])
            if (saved["identity"] == identity and saved["status"] == "passed"
                    and log.is_relative_to(state / "runs") and sha(log) == saved["sha256"]):
                _reports[identity] = str(log)
                return None
        except (OSError, ValueError, KeyError, TypeError):
            pass
    if identity in _cache:
        result, when = _cache[identity]
        if result is not None and time.monotonic() - when < 300:
            return result
    if os.name != "nt":
        return "Execution resource prerequisite: Windows AppContainer is required"
    cycle = state / "runs" / ("cycle-000000-" + uuid.uuid4().hex[:8])
    evidence = cycle / "evidence"
    evidence.mkdir(parents=True)
    gov.atomic(evidence / "project-qa-plan.json", {"configuration_sha256": project_runner.check_configuration(cfg)})
    scratch = project_scratch.allocate(cfg, evidence, "readiness")
    work = scratch / "project"
    work.mkdir()
    readonly = [runtime, *[Path(t["root"]) for t in cfg["execution_worker"].get("toolchains", [])],
                *[Path(t["path"]) for t in qa.get("read_roots", [])]]
    readonly = list(dict.fromkeys(readonly))
    # Probe exact executables, including subprocess launches, without project code.

    script = """import pathlib,subprocess,sys,tempfile,os,json
root=pathlib.Path.cwd()
assert root.name == 'project'
with tempfile.TemporaryDirectory(dir=os.environ['TEMP']) as d:
 p=pathlib.Path(d)/'test'; p.write_text('ok'); assert p.read_text() == 'ok'
for argv in json.loads(sys.argv[1]):
 subprocess.run(argv,check=True,timeout=15,stdout=subprocess.DEVNULL,stderr=subprocess.PIPE)
print('restricted resource probe passed')
"""
    tool_paths = [p for root in toolchains for p in (root, root / "bin") if p.is_dir()]
    command_parents = [project_runner.executable(runtime, name, toolchains, tools).parent
                       for name in sorted(command_names)]
    env = dict(os.environ, PATH=os.pathsep.join(map(str, [*command_parents, runtime, *tool_paths, *[p.parent for p in tools]])))
    boundary = dict(boundary_dir=evidence / "worker-boundaries", directory_metadata=[scratch.parent]) if root else {}
    error = None
    started = time.monotonic()
    gov.atomic(receipt, {"identity": identity, "status": "running", "cycle": cycle.name, "at": gov.utc()})
    try:
        code = isolated_worker.run([str(runtime / "python.exe"), "-c", script, json.dumps(probes)],
            cwd=work, scratch=scratch, readonly=readonly, env=env, log=evidence / "readiness.worker.log",
            timeout=60, writable_cwd=True, **boundary)
        if code:
            error = f"Execution resource prerequisite: restricted probe exit {code}; see {evidence / 'readiness.worker.log'}"
    except (OSError, ValueError, RuntimeError, TimeoutError) as exc:
        error = "Execution resource prerequisite: " + str(exc)[:1000] + "; evidence " + str(evidence)
    try:
        for journal in (evidence / "scratch-ownership").glob("*.json"):
            project_scratch.dispose(journal, cfg, evidence)
    except (OSError, ValueError) as exc:
        error = "Execution resource prerequisite: scratch cleanup requires reconciliation: " + str(exc)
    log = evidence / "readiness.worker.log"
    record = {"identity": identity, "status": "blocked" if error else "passed",
              "reason": error, "evidence": str(log), "sha256": sha(log) if log.is_file() else None,
              "elapsed_seconds": time.monotonic() - started, "at": gov.utc()}
    gov.atomic(cycle / "readiness.json", record)
    gov.atomic(receipt, record)
    gov.atomic(cycle / "result.json", {"outcome": "rejected" if error else "accepted", "readiness": identity, "error": error})
    _cache[identity] = (error, time.monotonic())
    _reports[identity] = str(evidence / "readiness.worker.log")
    return error


def describe(cfg, *, force=False):
    qa = cfg.get("project_qa") or {}
    if not (force or qa.get("scratch_root") or qa.get("system_tools") or qa.get("command_probes")):
        return None
    error = probe(cfg, force=force)
    try:
        tools = project_runner.system_tools(cfg)
        identity = gov.digest([project_runner.check_configuration(cfg), [(str(p), sha(p)) for p in tools]])
    except (OSError, ValueError, KeyError):
        identity = None
    return {"model_shell": "Unverified; model sandbox permissions may differ",
            "independent_runner": {"status": "blocked" if error else "ready",
                                   "reason": error, "evidence": _reports.get(identity)}}
