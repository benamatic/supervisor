"""Bounded independent execution-resource readiness through the QA boundary."""
import json
import os
from pathlib import Path
import time
import uuid
from typing import NamedTuple

import governance as gov
import isolated_worker
import project_runner
import project_scratch
from inventory import sha, verify_inventory

_cache = {}


class Observation(NamedTuple):
    reason: str | None
    evidence: str | None


def _required_commands(cfg):
    return {argv[0] for group in ("validation_commands", "test_commands") for argv in cfg.get(group, [])}


def _can_skip_probe(force, qa):
    return not (force or qa.get("scratch_root") or qa.get("system_tools") or qa.get("command_probes"))


def observe(cfg, *, force=False):
    qa = cfg.get("project_qa") or {}
    try:
        tools = project_runner.system_tools(cfg)
        root = project_scratch.root_for(cfg)
        runtime = project_runner.runtime(cfg)
        toolchains = [Path(t["root"]) for t in cfg["execution_worker"].get("toolchains", [])]
        commands = _required_commands(cfg)
        programs = {name: project_runner.executable(runtime, name, toolchains, tools) for name in sorted(commands)}
        read_roots = project_runner.verified_read_roots(cfg, include_suite=False, verifier=verify_inventory)
        for item in cfg.get("locked_dependencies", []):
            verify_inventory(item["cache"], item["cache_manifest"], item["cache_sha256"])
        if cfg.get("npm_dependencies"):
            item = cfg["npm_dependencies"]
            verify_inventory(item["path"], item["manifest"], item["sha256"])
        configuration = project_runner.check_configuration(cfg)
        identity = gov.digest([configuration, [(str(path), item["sha256"])
                               for path, item in zip(tools, qa.get("system_tools", []))]])
    except (OSError, ValueError, KeyError) as exc:
        return Observation("Execution resource prerequisite: " + str(exc)[:1000], None)
    if _can_skip_probe(force, qa):
        return Observation(None, None)
    probes = [[str(p), *item.get("probe_args", ["--version"])]
              for p, item in zip(tools, qa.get("system_tools", []))]
    overrides = qa.get("command_probes", {})

    def invalid_overrides(overrides):
        return (
            not isinstance(overrides, dict)
            or set(overrides) - commands
            or any(
                not gov.string_list(args) or any("\0" in arg for arg in args) for args in overrides.values()
            )
        )

    if (invalid_overrides(overrides)):
        return Observation("Execution resource prerequisite: invalid command_probes", None)
    seen = {str(p).casefold() for p in tools}

    def register_program(program, seen, probes, overrides, name):
        key = str(program).casefold()
        if key not in seen and program != runtime / "python.exe":
            probes.append([str(program), *overrides.get(name, ["--version"])])
            seen.add(key)

    for name, program in programs.items():
        register_program(program, seen, probes, overrides, name)
    state = Path(cfg["state_dir"])
    receipt = state / "execution-readiness" / (identity + ".json")

    def reusable_probe(saved, log, state):
        return (
            saved["identity"] == identity
            and saved["status"] == "passed"
            and log.is_relative_to(state / "runs")
            and sha(log) == saved["sha256"]
        )

    if receipt.is_file():
        try:
            saved = json.loads(receipt.read_text(encoding="utf-8"))
            log = Path(saved["evidence"])
            if (reusable_probe(saved, log, state)):
                return Observation(None, str(log))
        except (OSError, ValueError, KeyError, TypeError):
            pass
    if identity in _cache:
        observed, when = _cache[identity]
        if observed.reason is not None and time.monotonic() - when < 300:
            return observed
    if os.name != "nt":
        return Observation("Execution resource prerequisite: Windows AppContainer is required", None)
    cycle = state / "runs" / ("cycle-000000-" + uuid.uuid4().hex[:8])
    evidence = cycle / "evidence"
    evidence.mkdir(parents=True)
    gov.atomic(evidence / "project-qa-plan.json", {"configuration_sha256": configuration})
    scratch = project_scratch.allocate(cfg, evidence, "readiness")
    work = scratch / "project"
    work.mkdir()
    readonly = [runtime, *toolchains, *read_roots]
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

    def collect_tool_paths():
        return [p for root in toolchains for p in (root, root / "bin") if p.is_dir()]

    tool_paths = collect_tool_paths()

    def prepare_environment(tool_paths, evidence, scratch):
        command_parents = [program.parent for program in programs.values()]
        env = dict(
            os.environ,
            PATH=os.pathsep.join(
                map(str, [*command_parents, runtime, *tool_paths, *[p.parent for p in tools]])
            ),
        )
        boundary = (
            dict(boundary_dir=evidence / "worker-boundaries", directory_metadata=[scratch.parent])
            if root
            else {}
        )
        return env, boundary

    env, boundary = prepare_environment(tool_paths, evidence, scratch)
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

    def readiness_record(error, log, started):
        return {
            "identity": identity,
            "status": "blocked" if error else "passed",
            "reason": error,
            "evidence": str(log),
            "sha256": sha(log) if log.is_file() else None,
            "elapsed_seconds": time.monotonic() - started,
            "at": gov.utc(),
        }

    record = readiness_record(error, log, started)
    gov.atomic(cycle / "readiness.json", record)
    gov.atomic(receipt, record)
    gov.atomic(cycle / "result.json", {"outcome": "rejected" if error else "accepted", "readiness": identity, "error": error})
    observed = Observation(error, str(log))
    _cache[identity] = (observed, time.monotonic())
    return observed


def probe(cfg, *, force=False):
    return observe(cfg, force=force).reason


def describe(cfg, *, force=False, observation=None):
    qa = cfg.get("project_qa") or {}
    if not (force or qa.get("scratch_root") or qa.get("system_tools") or qa.get("command_probes")):
        return None
    observed = observation if observation is not None else observe(cfg, force=force)
    return {"model_shell": "Unverified; model sandbox permissions may differ",
            "independent_runner": {"status": "blocked" if observed.reason else "ready",
                                   "reason": observed.reason, "evidence": observed.evidence}}
