"""Foreground, checkpoint-driven Codex supervisor. Run `python agency.py --help`."""
from __future__ import annotations

import argparse
import contextlib
import hashlib
import importlib
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import threading
import time
import uuid
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from pathlib import Path, PurePosixPath

import codex_access
import agent_settings
import engine_settings
import engines
import governance as gov
from runner import Interrupted, run_owned

BASE = Path(__file__).resolve().parent
if str(BASE.parent) not in sys.path:
    sys.path.insert(0, str(BASE.parent))
STOPPED = False
REGISTRY_LOCK = threading.RLock()
_thread_indexes = {}
_worker_indexes = {}


def adapter_for(cfg):
    """Load an operator-installed, trusted adapter with the project interface."""
    module = importlib.import_module(cfg.get("adapter_module", "adapter"))
    if not callable(getattr(module, "snapshot", None)) or not callable(getattr(module, "make_packet", None)):
        raise AgencyError("Adapter must provide snapshot and make_packet")
    return module


class AgencyError(Exception):
    pass


class OutputSchemaError(AgencyError):
    """A native role response did not match its approved output schema."""


class Rejected(AgencyError):
    def __init__(self, reason, *, attempt=None, block=False, kind=None):
        super().__init__(reason)
        self.attempt, self.block = attempt, block
        self.kind = kind or ("behavioral" if attempt else "blocked" if block else "scheduling")


def unique_object(pairs):
    d = {}
    for k, v in pairs:
        if k in d:
            raise AgencyError(f"Duplicate JSON key {k!r}")
        d[k] = v
    return d


def load_json(path):
    try:
        return json.loads(Path(path).read_text(encoding="utf-8-sig"), object_pairs_hook=unique_object)
    except (OSError, ValueError) as exc:
        raise AgencyError(f"Cannot read JSON {path}: {exc}") from exc


def write_json(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + "." + uuid.uuid4().hex + ".tmp")
    try:
        with tmp.open("x", encoding="utf-8", newline="\n") as f:
            json.dump(value, f, ensure_ascii=False, indent=2, sort_keys=True)
            f.write("\n")
            f.flush()
            os.fsync(f.fileno())
        for n in range(6):
            try:
                os.replace(tmp, path)
                break
            except PermissionError:
                if n == 5:
                    raise
                time.sleep(.05 * (n + 1))
    finally:
        tmp.unlink(missing_ok=True)


def append_json(path, value):
    with Path(path).open("a", encoding="utf-8", newline="\n") as f:
        f.write(json.dumps(value, ensure_ascii=False, sort_keys=True) + "\n")
        f.flush()
        os.fsync(f.fileno())


def sha_file(path):
    import inventory
    return inventory.sha(Path(path))


def now():
    import datetime
    return datetime.datetime.now(datetime.timezone.utc).isoformat()


class Lock:
    """An OS-held lock. The file is retained so there is no unlink race."""
    def __init__(self, path):
        self.path, self.file = Path(path), None

    def __enter__(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.file = self.path.open("a+b")
        try:
            if self.path.stat().st_size == 0:
                self.file.write(b"0")
                self.file.flush()
            self.file.seek(0)
            if os.name == "nt":
                import msvcrt
                msvcrt.locking(self.file.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(self.file.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as exc:
            self.file.close()
            raise AgencyError(f"Another supervisor owns {self.path}") from exc
        return self

    def __exit__(self, *unused):
        if self.file:
            if os.name == "nt":
                import msvcrt
                self.file.seek(0)
                msvcrt.locking(self.file.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                import fcntl
                fcntl.flock(self.file.fileno(), fcntl.LOCK_UN)
            self.file.close()


def config_from(path, *, validate=True):
    from project_scope import reference_path, resolve_paths
    path = Path(path).resolve()
    cfg = load_json(path)
    if cfg.get("profile_version") == 2:
        from supervisor.sprint_runtime import config, profile_inputs
        profile_inputs(cfg)
        return dict(config(cfg), _config_path=str(path))
    for key in ("source_root", "state_dir"):
        if not isinstance(cfg.get(key), str):
            raise AgencyError(f"Missing config {key}")
    resolve_paths(path.parent, cfg, ("source_root", "state_dir"))
    source = Path(cfg["source_root"])
    for bindings in (cfg.get("task_prerequisites") or {}).values():
        for binding in bindings:
            resolve_paths(path.parent, binding, ("receipt",))
            if Path(binding["receipt"]).is_relative_to(source):
                raise AgencyError("Prerequisite receipts must be operator-owned outside the source")
    if cfg.get("mode") == "project" and cfg.get("disposable_stage_retention") is None:
        cfg["disposable_stage_retention"] = 2
    resolve_paths(path.parent, cfg, ("tasks_file", "toolchain_root", "ownership_lock_root", "requirements_file"), optional=True)
    worker = cfg.get("execution_worker") or {}
    resolve_paths(path.parent, worker, ("root", "manifest"), optional=True)
    for tool in worker.get("toolchains", []):
        resolve_paths(path.parent, tool, ("root", "manifest"))
    if "codex_read_roots" in cfg:
        cfg["codex_read_roots"] = [str((path.parent / p).resolve()) for p in cfg["codex_read_roots"]]
    if "reference_roots" in cfg:
        cfg["reference_roots"] = [str(reference_path(p, path.parent)) for p in cfg["reference_roots"]]
    if cfg.get("reference_revisions"):
        cfg["reference_revisions"] = {str(reference_path(p, path.parent)): revision
                                      for p, revision in cfg["reference_revisions"].items()}
    manifest = (cfg.get("change_qa") or {}).get("dependency_manifest")
    if manifest:
        resolve_paths(path.parent, manifest, ("path",))
    native = cfg.get("native_qa")
    binding = cfg.get("approved_plan") or {}
    if binding.get("path") and binding.get("sha256"):
        plan_path = (path.parent / binding["path"]).resolve()
        if sha_file(plan_path) != binding["sha256"]:
            raise AgencyError("Approved plan changed")
        plan = load_json(plan_path)
        if plan.get("native_checks") or any(r.get("native_platforms") for r in plan.get("requirements", [])):
            if not native:
                raise AgencyError("Approved native requirements need an operator native_qa configuration")
            native["checks"] = plan.get("native_checks", [])
            native["required_platforms"] = {r["id"]: r["native_platforms"] for r in plan["requirements"]
                                            if r.get("native_platforms")}
    if native:
        from native_qa.integration import policy as native_policy
        native["contract_sha256"] = gov.digest({key: sha_file(Path(cfg[key]))
            for key in ("requirements_file", "tasks_file") if cfg.get(key)})
        native_policy(cfg)
        resolve_paths(path.parent, native, ("attestations", "install_root"), optional=True)
        from project_scope import native_resource_bindings
        vms, endpoints = native_resource_bindings(native)
        for vm in vms:
            resolve_paths(path.parent, vm, ("disk",))
            endpoints.append(vm["guest"])
        for endpoint in endpoints:
            resolve_paths(path.parent, endpoint, ("ca", "cert", "key"))
    if cfg.get("requirements_file"):
        requirements = load_json(Path(cfg["requirements_file"])).get("requirements", [])
        native = native or {}
        covered = set(native.get("guest_acceptance", {}).items())
        covered.update((rid, check["platform"]) for check in native.get("checks", []) for rid in check["requirements"])
        for requirement in requirements:
            for platform in requirement.get("native_platforms", []):
                if (requirement["id"], platform) not in covered:
                    raise AgencyError("Required native platform lacks an approved check: " + requirement["id"])
    qa = cfg.get("project_qa") or {}
    if qa.get("generated_outputs"):
        import project_runner
        project_runner.generated_outputs(cfg)
    if qa.get("scratch_root"):
        qa["scratch_root"] = str((path.parent / qa["scratch_root"]).absolute())
    for item in qa.get("system_tools", []):
        item["path"] = str((path.parent / item["path"]).absolute())
    for item in qa.get("read_roots", []):
        resolve_paths(path.parent, item, ("path", "manifest"))
    if cfg.get("protected_suite"):
        resolve_paths(path.parent, cfg["protected_suite"], ("root", "manifest"))
    if cfg.get("adapter_module") == "github_issues" and cfg.get("workflow", "routed" if cfg["mode"] == "project" else "legacy") != "routed":
        raise AgencyError("GitHub issue routing requires the routed workflow")
    cfg["_config_path"] = str(path)
    import qa_oversight
    import change_qa
    qa_oversight.policy(cfg)
    change_qa.mappings(cfg)
    if not Path(cfg["source_root"]).is_dir():
        raise AgencyError("Source root does not exist")
    source, state = Path(cfg["source_root"]), Path(cfg["state_dir"])
    if state == source or state.is_relative_to(source) or source.is_relative_to(state):
        raise AgencyError("Source and supervisor state must be separate directories")
    if cfg.get("source_excludes"):
        import adapter
        adapter.validate_source_excludes(source, cfg["source_excludes"])
    if cfg.get("mode") not in ("fixture", "project"):
        raise AgencyError("Config mode must be fixture or project")
    roots = cfg.get("reference_roots", [])
    revisions = cfg.get("reference_revisions", {})
    if (not gov.string_list(roots) or any(not Path(p).is_absolute() for p in roots)
            or not isinstance(revisions, dict)):
        raise AgencyError("Invalid reference roots or revisions")
    resolved_roots = {Path(p).resolve() for p in roots}
    for name, revision in revisions.items():
        if (not isinstance(name, str) or not Path(name).is_absolute() or not isinstance(revision, str)
                or not re.fullmatch(r"[0-9a-f]{40}", revision)
                or Path(name).resolve() not in resolved_roots):
            raise AgencyError("Each reference revision must pin a listed absolute reference root")
    if "codex" in cfg and (not gov.string_list(cfg["codex"]) or not cfg["codex"] or not all(cfg["codex"])):
        raise AgencyError("Invalid Codex argv")
    if any(arg.lower() in {"exec", "resume", "fork"} or "danger-full-access" in arg.lower()
           or arg.lower().startswith("--dangerously-") for arg in cfg.get("codex", [])[1:]):
        raise AgencyError("Codex prefix must use a fresh, sandboxed exec without bypass flags")
    for k in ("validation_commands", "test_commands"):
        commands = cfg.get(k, [])
        if not isinstance(commands, list) or any(not gov.string_list(c) or not c or not all(c) for c in commands):
            raise AgencyError(f"Invalid argv list {k}")
    if cfg.get("guest_leases"):
        raise AgencyError("External guest leases are not supported by the project adapter")
    retention = cfg.get("disposable_stage_retention")
    if retention is not None and (type(retention) is not int or retention < 0):
        raise AgencyError("disposable_stage_retention must be a nonnegative integer")
    if cfg["mode"] == "project":
        if path.is_relative_to(source) or path.is_relative_to(state / "runs"):
            raise AgencyError("Keep the operator profile outside editable source and worker directories")
        import project_runner
        if cfg.get("workflow", "routed") != "routed":
            raise AgencyError("Project profiles require the routed workflow for protected acceptance gates")
        if validate:
            project_runner.validate(cfg)
    return cfg


def empty_state():
    return {"version": 1, "status": "idle", "cycle": 0, "checkpoint": None, "attempts": {},
            "decisions": [], "rejections": [], "task_blocks": {}, "last_result": None, "active": None,
            "reconciliation_required": False, "yield_sha256": None, "generation": 0, "queue": {}}


def valid_record_map(records, validate):
    return isinstance(records, dict) and all(isinstance(row, dict) and validate(key, row) for key, row in records.items())


def read_state(root):
    p = root / "state.json"
    s = load_json(p) if p.exists() else empty_state()
    if not isinstance(s, dict) or type(s.get("version")) is not int or s["version"] != 1:
        raise AgencyError("Unsupported state version")
    # Earlier version-one checkpoints did not include the rejection index.
    s.setdefault("rejections", [])
    if not isinstance(s["rejections"], list):
        raise AgencyError("Invalid rejection index")
    required = set(empty_state())
    statuses = {"idle", "running", "paused", "stopped", "interrupted", "blocked", "no_work", "completed"}
    if not required <= set(s):
        raise AgencyError(f"Malformed supervisor state {p}; preserve it for inspection")
    required_types = {"status": str, "attempts": dict, "task_blocks": dict, "queue": dict,
                      "decisions": list}
    optional_types = {"checkpoint": dict, "active": dict, "last_result": dict, "yield_sha256": str}
    if (any(not isinstance(s[k], typ) for k, typ in required_types.items())
            or any(not isinstance(s[k], (typ, type(None))) for k, typ in optional_types.items())
            or s["status"] not in statuses or type(s["reconciliation_required"]) is not bool
            or any(type(s[k]) is not int or s[k] < 0 for k in ("cycle", "generation"))):
        raise AgencyError(f"Malformed supervisor state {p}; preserve it for inspection")
    if s["checkpoint"] is not None:
        identity(s["checkpoint"])
    records = (*s["decisions"], *s["task_blocks"].values())
    if (any(not isinstance(rows, list) or any(not isinstance(row, dict) for row in rows)
            for rows in s["attempts"].values()) or any(not isinstance(record, dict) for record in records)
            or any(not {"task_id", "outcome", "cycle_id", "checkpoint", "proof_path", "task_signature"} <= set(d)
                   for d in s["decisions"])
            or any(not isinstance(b.get("reason"), str) for b in s["task_blocks"].values())):
        raise AgencyError(f"Malformed attempt history in {p}; preserve it for inspection")
    pending = s.get("routed_tasks", {})
    if not valid_record_map(pending, lambda tid, task:
            task.get("id") == tid and task.get("queue") in ("integration", "break-fix")
            and all(gov.string_list(task.get(key)) for key in ("scope", "criteria", "evidence"))):
        raise AgencyError("Malformed routed task ledger; preserve it for inspection")
    claims = s.get("engineering_claims", {})
    if not valid_record_map(claims, lambda tid, claim:
            claim.get("state") in ("assigned", "prepared", "failed") and isinstance(claim.get("task_signature"), str)
            and isinstance(claim.get("active"), dict) and claim["active"].get("task_id") == tid):
        raise AgencyError("Malformed engineering claims; preserve state for inspection")
    dispatch = s.get("queue_dispatch")
    if dispatch is not None and (not isinstance(dispatch, dict) or dispatch.get("queue") not in ("integration", "break-fix")
                                 or type(dispatch.get("count")) is not int or not 1 <= dispatch["count"] <= 3):
        raise AgencyError("Malformed queue dispatch history")
    revisions = s.get("task_revisions", {})
    if not valid_record_map(revisions, lambda _, row:
            isinstance(row.get("current"), str) and valid_record_map(row.get("history"), lambda _, item:
                isinstance(item.get("attempts"), list) and isinstance(item.get("block"), (dict, type(None))))):
        raise AgencyError("Malformed task revision history")
    return s


def identity(s):
    for k in ("source_id", "tree_id", "candidate_id"):
        if not isinstance(s.get(k), str) or not s[k]:
            raise AgencyError(f"Snapshot missing {k}")
    return {k: s[k] for k in ("source_id", "tree_id", "candidate_id")}


def snapshot(cfg):
    s = adapter_for(cfg).snapshot(cfg)
    identity(s)
    if not isinstance(s.get("files"), dict):
        raise AgencyError("Adapter snapshot must contain a file hash map")
    if cfg.get("_staged"):
        if os.name == "nt" and cfg.get("mode") == "project":
            expected_modes = {n: m for n, m in cfg.get("_base_git_modes", {}).items()
                              if s["files"].get(n) is not None}
            if s.get("git_modes", {}) != expected_modes:
                raise AgencyError("Windows Git executable mode changes require an operator checkpoint")
        # The adapter follows project inventory rules. The disposable stage
        # must additionally contain no hidden caches or unrecorded files.
        root = Path(cfg["source_root"])
        actual = set()
        for directory, dirs, files in os.walk(root, followlinks=False):
            here = Path(directory)
            if here == root and ".git" in dirs:
                dirs.remove(".git")
            for name in dirs + files:
                p = here / name
                if p.is_symlink() or (hasattr(p, "is_junction") and p.is_junction()):
                    raise AgencyError(f"Unexpected link in disposable stage: {p}")
            actual.update((here / name).relative_to(root).as_posix() for name in files)
        expected = {name for name, digest in s["files"].items() if digest is not None}
        if actual != expected:
            raise AgencyError("Disposable stage contains files outside the recorded inventory")
    return s


def safe_relative(name):
    from project_scope import canonical_scope
    try:
        if name == "." or canonical_scope([name]) != [name] or name.endswith("/"):
            raise ValueError("Not a canonical file path")
    except ValueError as exc:
        raise AgencyError(f"Unsafe relative path {name!r}") from exc
    return PurePosixPath(name)


def safe_path(root, name):
    p = root.joinpath(*safe_relative(name).parts)
    if not p.resolve().is_relative_to(root.resolve()):
        raise AgencyError(f"Path escapes root {name!r}")
    for q in (p, *p.parents):
        if q == root:
            break
        if q.is_symlink() or (hasattr(q, "is_junction") and q.is_junction()):
            raise AgencyError(f"Links are not supported in staged files: {name!r}")
    return p


def scoped(name, scope):
    safe_relative(name)
    from project_scope import canonical_scope, matches
    try:
        return matches(name, canonical_scope(scope))
    except ValueError as exc:
        raise AgencyError(str(exc)) from exc


def changed_files(a, b):
    return sorted(k for k in a.keys() | b.keys() if a.get(k) != b.get(k))


def same_tree(left, right):
    """Exact logical source inventory comparison at a trusted boundary."""
    return all(left[key] == right[key] for key in ("files", "source_id", "tree_id"))


def snapshot_changes(base, target):
    changes = set(changed_files(base["files"], target["files"]))
    changes.update(changed_files(base.get("executable_modes", {}), target.get("executable_modes", {})))
    return sorted(changes)


def stage_config(cfg, stage, base):
    return dict(cfg, source_root=str(stage), _staged=True, _base_candidate_id=base["candidate_id"],
                _base_source_id=base["source_id"], _base_manifest_sha256=base.get("manifest_sha256", ""),
                _base_identity_file=base.get("identity_file", ""), _inventory_names=list(base["files"]),
                _base_git_modes=base.get("git_modes", {}))


def make_stage(cfg, base, stage, cycle_dir, should_stop):
    import inventory
    started = time.monotonic()
    copied_files = copied_bytes = cloned_files = 0
    stage.mkdir(parents=True)
    src = Path(cfg["source_root"])
    for name, expected in base["files"].items():
        if should_stop():
            raise Interrupted("Stopped while copying stage")
        source, target = safe_path(src, name), safe_path(stage, name)
        if expected is None:
            if source.exists():
                raise AgencyError(f"Source changed while staging {name}")
            continue
        if not source.is_file():
            raise AgencyError(f"Source changed while staging {name}")
        target.parent.mkdir(parents=True, exist_ok=True)
        if inventory.materialize(source, target):
            cloned_files += 1
        else:
            copied_files += 1
            copied_bytes += target.stat().st_size
    if cfg["mode"] == "project":
        env = dict(child_environment(), GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull,
                   GIT_CONFIG_SYSTEM=os.devnull)
        # The staged path can exceed MAX_PATH even when the source path does not.
        # Keep this setting in the disposable repository for later role Git calls.
        commands = [["git", "init", "-q", "--template="], ["git", "config", "--local", "core.longpaths", "true"],
                    ["git", "-c", "core.autocrlf=false", "add", "--force", "--all", "--", "."]]
        if os.name == "nt":
            for name, mode in base.get("git_modes", {}).items():
                if mode == "100755":
                    commands.append(["git", "update-index", "--chmod=+x", "--", name])
                elif mode == "120000":
                    # Preserve Windows' materialized Git symlink in the stage
                    # index without creating a host filesystem link.
                    raw = (stage / name).read_bytes()
                    oid = hashlib.sha1(b"blob " + str(len(raw)).encode() + b"\0" + raw).hexdigest()
                    commands.append(["git", "hash-object", "-w", "--no-filters", "--", name])
                    commands.append(["git", "update-index", "--cacheinfo", "120000", oid, name])
        commands.append(["git", "-c", "user.name=Supervisor", "-c", "user.email=supervisor@localhost",
                         "-c", "commit.gpgsign=false", "commit", "--quiet", "--allow-empty", "--no-gpg-sign", "-m", "Disposable stage baseline"])
        for i, args in enumerate(commands):
            code = run_owned(args, cwd=stage, stdin_path=None, stdout_path=cycle_dir / f"stage-git-{i}.out",
                             stderr_path=cycle_dir / f"stage-git-{i}.err", env=env, should_stop=should_stop)
            if code:
                raise AgencyError("Could not initialize disposable stage inventory")
    with inventory.measure() as counters:
        current = snapshot(stage_config(cfg, stage, base))
    if not same_tree(current, base):
        raise AgencyError("Disposable stage inventory differs from source")
    gov.atomic(cycle_dir / "stage-metrics.json", {"seconds": round(time.monotonic() - started, 3),
               "files_copied": copied_files, "bytes_copied": copied_bytes, "files_cloned": cloned_files, **counters})


def control(root):
    p = root / "control.json"
    return load_json(p).get("signal", "stop") if p.exists() else "run"


def signal_control(root, value):
    write_json(root / "control.json", {"signal": value, "at": now()})


def check_yield(cfg, state, current, root):
    if not cfg.get("enabled", False):
        raise AgencyError("Profile is disabled")


def failure_count(state, task):
    """Count engineering failures, excluding explicitly nonbehavioral rejections."""
    key = task.get("_agency_budget_key")
    classifications = {r.get("cycle_id"): r.get("classification") for r in state.get("rejections", [])}
    return sum(row.get("outcome") == "failed"
               and classifications.get(row.get("cycle_id"), "behavioral") == "behavioral"
               and (not key or row.get("budget_key") == key)
               for row in state["attempts"].get(task["id"], []))


def block_applies(block, task, tree_id):
    key = block.get("budget_key")
    if key:
        return key == task.get("_agency_budget_key")
    return bool(block.get("permanent") or block.get("tree_id") == tree_id)


def guest_retry_revision(cfg=None, task=None):
    revision = [sha_file(BASE / name) for name in (
        "functional_qa.py", "native_qa/guest_test.py", "native_qa/integration.py", "routed.py")]
    native = (cfg or {}).get("native_qa") or {}
    if task and native:
        from native_qa.integration import guest_role_key, guest_role_record, desktop_resource_paths
        platforms = {native["guest_acceptance"][rid] for rid in task.get("requirement_ids", [])
                     if rid in native.get("guest_acceptance", {})}
        for platform in sorted(platforms):
            try:
                recipe = native["builds"][platform]
                resources = []
                for path in desktop_resource_paths(recipe):
                    try:
                        info = path.stat()
                        resources.append([str(path), info.st_size, info.st_mtime_ns])
                    except OSError:
                        resources.append([str(path), None])
                revision.append([gov.digest(recipe), resources, guest_role_key(native, platform),
                                 guest_role_record(cfg["state_dir"], native, platform)])
            except (ValueError, KeyError, OSError, TypeError):
                revision.append([platform, "unavailable"])
    return gov.digest(revision)


def clear_scheduling_annotations(task):
    """Discard derived scheduling flags before evaluating a durable task again."""
    for key in ("_agency_verified", "_agency_revalidate", "_agency_verify_existing",
                "_agency_evidence_repair", "_agency_history", "_agency_budget_key", "_agency_redesign_investigation", "_agency_design_continuation"):
        task.pop(key, None)


def implementation_current(cfg, ledger, rid, gate, gate_cache):
    """Validate an unchanged requirement against current or reviewed compatible controls."""
    import approved_plan
    record = ledger.get("implemented", {}).get(rid) or ledger.get("verification", {}).get(rid, {})
    if (record.get("definition") != gov.digest(ledger["active"][rid])
            or not record.get("evidence_sha256") or not record.get("gate_sha256")):
        return False
    old = record["gate_sha256"]
    if old not in gate_cache:
        gate_cache[old] = approved_plan.compatible_implementation_gate(cfg, old, gate)
    return gate_cache[old]


def annotate_delivery(task, lifecycle, accepted_revision):
    """Use one delivery rule for canonical and routed task revisions."""
    delivered = set(lifecycle) <= {"delivered"}
    if delivered:
        task["_agency_verified"] = True
    if delivered != accepted_revision or "regressed" in lifecycle:
        task["_agency_revalidate"] = True


def accepted_decisions(state, candidate_id, mode):
    """Project accepted task revisions once for dependency and dispatch decisions."""
    latest, done = {}, set()
    for decision in state["decisions"]:
        if decision.get("outcome") == "accepted":
            pair = decision["task_id"], decision.get("task_signature")
            latest[pair] = max(latest.get(pair, ""), decision.get("cycle_id", ""))
            if mode == "fixture" or decision.get("checkpoint", {}).get("candidate_id") == candidate_id:
                done.add(pair)
    return latest, done


def continuation_decision(task, state, tree_id, candidate_id, mode, decisions, blocked, repair_limit):
    """The shared dispatch and status disposition for one prepared task."""
    tid = task["id"]
    block = state["task_blocks"].get(tid)
    pair = tid, task_signature(task)
    verified, done = decisions
    accepted = pair in done or (task.get("_agency_verified") and pair in verified)
    recovery = task.get("_agency_redesign_investigation") or task.get("_agency_design_continuation")
    failures = failure_count(state, task)
    record = {"task_id": tid, "owner": "engineering", "dependencies": task.get("dependencies", []),
              "action": "dispatch", "reason": "Ready", "wake": None}
    if tid in blocked:
        record.update(action="wait", reason="Prerequisite unavailable", wake="prerequisite")
    elif not recovery and accepted and not task.get("_agency_revalidate"):
        record.update(action="complete", reason="Accepted task revision")
    elif not recovery and block and block_applies(block, task, tree_id):
        record.update(action="wait", reason=block.get("reason", "Blocked"),
                      owner=block.get("owner", "operator"), wake="block revision")
    elif not recovery and int(task.get("prior_attempts", 0)) + failures >= repair_limit:
        record.update(action="architecture", reason="Repair budget exhausted", owner="departmental architecture",
                      wake="reviewed design")
    elif task.get("_agency_redesign_investigation"):
        record.update(action="investigate", reason="Exhausted repair investigation", owner="departmental architecture")
    elif task.get("_agency_design_continuation"):
        record.update(action="dispatch", reason="Reviewed architectural continuation")
    elif task.get("_agency_verify_existing"):
        record.update(action="verify", reason="Revalidate accepted implementation")
    return record


def eligible(packet, state, tree_id, candidate_id, mode, decisions=None, repair_limit=3):
    blocked = {b.get("id") for b in packet.get("blockers", []) if isinstance(b, dict)}
    decisions = decisions if decisions is not None else accepted_decisions(state, candidate_id, mode)
    result, projection, seen = [], {}, set()
    for task in packet.get("ready_tasks", []):
        if not isinstance(task, dict) or not isinstance(task.get("id"), str) or task["id"] in seen:
            raise AgencyError("Invalid or duplicate task ID")
        tid = task["id"]
        seen.add(tid)
        decision = continuation_decision(task, state, tree_id, candidate_id, mode, decisions, blocked, repair_limit)
        projection[tid] = decision
        if decision["action"] == "architecture":
            state["task_blocks"][tid] = {"reason": "Three unsuccessful fixes require fresh investigation",
                "permanent": True, "owner": "departmental architecture",
                **({"budget_key": task["_agency_budget_key"]} if task.get("_agency_budget_key") else {})}
        if decision["action"] not in ("dispatch", "verify", "investigate"):
            continue
        if not all(gov.string_list(task.get(k)) for k in ("scope", "evidence", "criteria")) or not task["scope"]:
            raise AgencyError(f"Invalid task packet {tid}")
        for path in task["scope"]:
            if path != ".":
                safe_relative(path[:-1] if path.endswith("/") else path)
        result.append(task)
    packet["continuation_decisions"] = projection
    return result


def engineering_dependency_ids(accepted, latest_cycles, signatures, revalidating, blocks, pending_parents):
    """Permit unchanged accepted dependencies while candidate regression QA is pending."""
    return accepted | {tid for tid, signature in latest_cycles
                       if tid in revalidating and signature == signatures.get(tid)
                       and tid not in blocks and tid not in pending_parents}


def order_candidate_tasks(state, tasks):
    import routed
    tasks.sort(key=lambda task: (-int(task.get("priority", 0)),
               task.get("queue", "integration") != "break-fix",
               bool(task.get("_agency_revalidate"))))
    routed.fair_order(state, tasks)
    # A new engineering candidate already carries the full regressed
    # requirement floor. Avoid repeatedly dispatching standalone read-only
    # revalidation ahead of that work after a queue rotation.
    tasks.sort(key=lambda task: (-int(task.get("priority", 0)),
                                 bool(task.get("_agency_verify_existing"))))


def packet_for(cfg, state, current, *, persist_requirements=True):
    raise AgencyError("Legacy task, role or policy execution requires its compatible pinned v0.3.x release")


def _packet_for(cfg, state, current, *, persist_requirements=True):
    raise AgencyError("Legacy task, role or policy execution requires its compatible pinned v0.3.x release")



def current_policy(cfg, root):
    raise AgencyError("Legacy task, role or policy execution requires its compatible pinned v0.3.x release")


def bounded_packet(p, maximum, *, approved=False):
    p = dict(p)
    p["ready_tasks"] = p["ready_tasks"][:8]
    if not approved:
        p["blockers"] = p["blockers"][:8]
        p["references"] = p["references"][:12]
    while len(json.dumps(p, ensure_ascii=False).encode("utf-8")) > maximum and len(p["ready_tasks"]) > 1:
        p["ready_tasks"].pop()
    while len(json.dumps(p, ensure_ascii=False).encode("utf-8")) > maximum and p.get("decisions"):
        p["decisions"].pop(0)
    if len(json.dumps(p, ensure_ascii=False).encode("utf-8")) > maximum and not approved:
        raise AgencyError("A task packet exceeds max_packet_bytes; narrow its references")
    return p


def validate_schema(value, schema):
    if "anyOf" in schema:
        for alternative in schema["anyOf"]:
            try:
                validate_schema(value, alternative)
                return
            except OutputSchemaError:
                continue
        raise OutputSchemaError("Output does not match an approved schema alternative")
    typ = schema["type"]
    if typ == "object":
        if not isinstance(value, dict) or set(value) != set(schema["required"]):
            raise OutputSchemaError("Output object has missing or unexpected fields")
        for k, v in value.items():
            validate_schema(v, schema["properties"][k])
    elif typ == "array":
        if not isinstance(value, list) or len(value) > 100:
            raise OutputSchemaError("Invalid or oversized output array")
        for v in value:
            validate_schema(v, schema["items"])
    elif typ == "string":
        if not isinstance(value, str) or not value.strip() or len(value) > 8000:
            raise OutputSchemaError("Invalid output string")
    elif typ == "null" and value is not None:
        raise OutputSchemaError("Expected null")
    if "enum" in schema and value not in schema["enum"]:
        raise OutputSchemaError("Invalid output enum")


def parse_events(path):
    threads, completed = [], 0
    with path.open(encoding="utf-8-sig", errors="strict") as f:
        for line in f:
            if not line.strip():
                continue
            try:
                event = json.loads(line, object_pairs_hook=unique_object)
            except ValueError as exc:
                raise AgencyError("Malformed Codex JSONL event") from exc
            if not isinstance(event, dict):
                raise AgencyError("Invalid Codex JSONL event")
            if event.get("type") == "thread.started":
                threads.append(event.get("thread_id"))
            if event.get("type") == "turn.completed":
                completed += 1
            # The CLI can emit reconnect notices as error events before a
            # successfully completed turn. Preserve them in JSONL and accept
            # only this narrowly recognized transient notice.
            reconnect = (event.get("type") == "error" and isinstance(event.get("message"), str)
                         and re.match(r"^Reconnecting\.\.\.\s+\d+/\d+\s+\(stream disconnected before completion:",
                                      event["message"], re.IGNORECASE))
            if event.get("type") == "turn.failed" or (event.get("type") == "error" and not reconnect):
                raise AgencyError("Codex reported a failed turn")
    if len(threads) != 1 or not isinstance(threads[0], str) or not threads[0] or completed != 1:
        raise AgencyError("Expected one new thread and one completed turn")
    return threads[0]


def thread_registry_signature(path):
    try:
        st = path.stat()
        # Windows timestamps can remain unchanged across quick same-size writes.
        with path.open("rb") as stream:
            head = stream.read(4096)
            stream.seek(max(0, st.st_size - 4096))
            tail = stream.read(4096)
        return (st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns, st.st_ctime_ns,
                hashlib.sha256(head + tail).digest())
    except FileNotFoundError:
        return None


def register_observed(path, root, cycle_id, phase, *, ids=None):
    """Index even interrupted or malformed turns without retaining their context."""
    if not path.is_file():
        return False
    if ids is None:
        ids = codex_access.event_summary(path)["agents"]
    registry = root / "threads.jsonl"
    signature = thread_registry_signature(registry)
    cached = _thread_indexes.get(registry)
    if cached and cached[0] == signature:
        known = cached[1]
    else:
        known = {}
        if registry.exists():
            with registry.open(encoding="utf-8") as f:
                for row in (json.loads(line) for line in f if line.strip()):
                    if row["thread_id"] in known and known[row["thread_id"]] != row:
                        raise AgencyError("Conflicting thread registry identity")
                    known[row["thread_id"]] = row
        _thread_indexes[registry] = (signature, known)
    duplicate = False
    for thread in sorted(ids):
        if thread in known:
            old = known[thread]
            if old.get("cycle") != cycle_id or old.get("phase") != phase:
                duplicate = True
        else:
            row = {"thread_id": thread, "phase": phase, "cycle": cycle_id, "at": now()}
            append_json(registry, row)
            known[thread] = row
    _thread_indexes[registry] = (thread_registry_signature(registry), known)
    return duplicate


def archive_python_syntax(path):
    """Parse bounded Python members of a verified application archive without executing them."""
    import ast
    import hashlib
    import zipfile
    results = []
    with zipfile.ZipFile(path) as archive:
        members = [info for info in archive.infolist() if info.filename.endswith(".py")]
        if len(members) > 128 or sum(info.file_size for info in members) > 1048576:
            return {"status": "outside_budget"}
        for info in members:
            raw = archive.read(info)
            row = {"member": info.filename, "sha256": hashlib.sha256(raw).hexdigest()}
            try:
                tree = ast.parse(raw, filename=info.filename)
                row["status"] = "parsed"
                row["try_blocks"] = [
                    {"line": node.lineno, "column": node.col_offset,
                     "handlers": [{"line": h.lineno, "column": h.col_offset} for h in node.handlers]}
                    for node in ast.walk(tree) if isinstance(node, (ast.Try, ast.TryStar))]
            except (SyntaxError, ValueError, RecursionError) as exc:
                row.update(status="invalid", error=str(exc))
            results.append(row)
    return {"status": "measured", "members": results}


def verified_proof_excerpts(definitions, selected):
    """Allocate bounded proof excerpts fairly across the requested criteria."""
    selected = sorted(set(selected) & definitions.keys())
    excerpts = []
    criterion_limit = min(24000, 240000 // max(1, len(selected)))
    for rid in selected:
        entry = definitions[rid]
        budget = criterion_limit
        proofs = list(entry["proofs"].items())
        for position, (key, proof) in enumerate(proofs):
            files = []
            proof_budget = min(12000, budget // max(1, len(proofs) - position))
            kinds = [kind for kind in ("source", "artifact_source", "result", "log") if proof.get(kind)]
            for number, kind in enumerate(kinds):
                archive = proof[kind] if kind == "artifact_source" else None
                name, expected = ((archive["path"], archive["sha256"]) if archive else
                                  (proof.get(kind), proof.get(kind + "_sha256")))
                path = Path(name)
                item = {"kind": kind, "path": name, "sha256": expected}
                if archive:
                    item["member"] = archive["member"]
                if not expected or not path.is_file() or sha_file(path) != expected:
                    item["status"] = "unavailable_or_changed"
                elif proof_budget <= 0:
                    item["status"] = "budget_exhausted"
                else:
                    limit = min(6000 if archive else 4000, max(1, proof_budget // (len(kinds) - number)))
                    if archive:
                        import zipfile
                        item["python_syntax"] = archive_python_syntax(path)
                        with zipfile.ZipFile(path) as source, source.open(archive["member"]) as stream:
                            raw = stream.read(limit + 1)
                    else:
                        with path.open("rb") as stream:
                            raw = stream.read(limit + 1)
                    item.update(status="excerpt" if len(raw) > limit else "available",
                                text=raw[:limit].decode("utf-8", errors="replace"))
                    used = min(limit, len(raw))
                    proof_budget -= used
                    budget -= used
                files.append(item)
            excerpts.append({"requirement_id": rid, "proof_id": key, "assertion": proof["assertion"],
                             "aliases": [alias for alias, target in entry.get("proof_aliases", {}).items()
                                         if target == key], "files": files})
    return excerpts


def invoke(cfg, state, root, cycle_dir, phase, envelope, stage, should_stop, *, track_phase=True, invocation_label=None):
    raise AgencyError("Legacy task, role or policy execution requires its compatible pinned v0.3.x release")


def child_environment():
    env = dict(os.environ)
    env.pop("SUPERVISOR_GITHUB_TOKEN", None)
    return env


def base_env(cfg, cycle_dir, stage, target, base, task):
    pointer = Path(cfg["state_dir"]) / "current-candidate.json"
    previous = load_json(pointer).get("proof_path", "") if pointer.exists() else ""
    evidence = cycle_dir / "evidence"
    evidence.mkdir(exist_ok=True)
    env = dict(child_environment(), PYTHONDONTWRITEBYTECODE="1", GIT_OPTIONAL_LOCKS="0",
                AGENCY_STAGE=str(stage), AGENCY_EVIDENCE=str(evidence),
                AGENCY_STOP_FILE=str(evidence / "broker-stop"),
                AGENCY_SOURCE_ID=target["source_id"], AGENCY_TREE_ID=target["tree_id"],
                AGENCY_BASE_CANDIDATE_ID=base["candidate_id"], AGENCY_BASE_PROOF=previous,
                AGENCY_CONFIG=cfg["_config_path"], AGENCY_CYCLE_ID=cycle_dir.name,
                AGENCY_TASK_ID=task["id"], AGENCY_QA_KIND=task.get("qa_kind", ""),
                AGENCY_PARENT_PID=str(os.getpid()))
    env.pop("SUPERVISOR_GITHUB_TOKEN", None)
    return env


def command(cfg, argv, stage, directory, name, env, should_stop, *, timeout=None):
    stdout = directory / (name + ".stdout.log")
    stderr = directory / (name + ".stderr.log")
    started = time.monotonic()
    code = run_owned(argv, cwd=stage, stdin_path=None, stdout_path=stdout, stderr_path=stderr,
                     env=env, should_stop=should_stop, timeout=timeout)
    return {"argv": argv, "exit_code": code, "stdout": str(stdout), "stderr": str(stderr),
            "seconds": round(time.monotonic() - started, 3),
            "stdout_sha256": sha_file(stdout), "stderr_sha256": sha_file(stderr)}


def phase_reserve(cfg, active):
    policy = (active.get("policy") or {}).get("settings", {})
    return min(30, cfg.get("phase_timeout_seconds") or gov.LIMITS["phase_seconds"],
               policy.get("phase_seconds") or gov.LIMITS["phase_seconds"])


def check_budget(cfg, state, ceiling):
    active = state.get("active") or {}
    remaining = min(gov.LIMITS["task_seconds"] - (time.time() - active.get("started_epoch", time.time())),
                    (active.get("continuation") or {}).get("deadline", float("inf")) - time.time())
    used = gov.phase_count(Path(cfg["state_dir"]), active.get("cycle_id"), active.get("proposal_attempt"))
    reserved = max(0, active.get("planned_model_calls", 0) - used) if active.get("cycle_id") else 0
    configured = (cfg.get("operation_budgets") or {}).get("test", cfg.get("check_timeout_seconds") or ceiling)
    limit = min(ceiling, configured, remaining - reserved * phase_reserve(cfg, active))
    if limit <= 0:
        raise TimeoutError("Task deadline exhausted")
    return limit


def pending_continuation(state, task, current, cfg):
    """Use only the latest outcome for this task, never an older timeout."""
    latest = next((r for r in reversed(state.get("rejections", []))
                   if r.get("task_id") == task["id"]), {})
    continuation = latest.get("continuation")
    if (not continuation or latest.get("baseline") != current["tree_id"]
            or continuation.get("task_signature") != task_signature(task)
            or continuation.get("approved_plan") != (cfg.get("approved_plan") or {}).get("sha256")):
        return None
    # A later acceptance consumes the continuation even if the same task is
    # subsequently revalidated against an unchanged tree.
    cycle = latest.get("cycle_id", "")
    match = re.fullmatch(r"cycle-(\d+)-[a-f0-9]+", cycle)
    if not match:
        return None
    for decision in state.get("decisions", []):
        if decision.get("task_id") != task["id"] or decision.get("outcome") != "accepted":
            continue
        accepted = re.fullmatch(r"cycle-(\d+)-[a-f0-9]+", decision.get("cycle_id", ""))
        if accepted and int(accepted[1]) >= int(match[1]):
            return None
    return continuation


def safe_timeout_continuation(cfg, root, state, cycle, base, task):
    """Continue safe stopped QA or isolated local checks with a verified retained candidate."""
    active = state["active"]
    plan = (cfg.get("approved_plan") or {}).get("sha256")
    path = cycle / "staged-candidate.json"
    phase = active.get("phase")
    if not plan or phase not in ("routed_qa", "trusted_checks") or not path.is_file():
        return None
    if phase == "trusted_checks":
        from project_runner import verified_check_timeout
        timeout = active.get("check_timeout")
        if (not timeout or task.get("origin") or task.get("lineage")
                or verified_check_timeout(cfg, cycle, timeout["stem"]) != timeout):
            return None
    import isolated_worker
    if uncertain_effects(active) or pending_worker_records(root) or isolated_worker.pending(cycle):
        return None
    saved = load_json(path)
    if saved.get("task_signature") != task_signature(task) or identity(saved["baseline"]) != identity(base):
        return None
    previous = active.get("continuation") or {}
    deadline = previous.get("deadline", active["started_epoch"] + gov.LIMITS["task_seconds"])
    count = previous.get("count", 0)
    if phase == "trusted_checks":
        # The approved test-operation cap is unchanged. A single safe retry may
        # consume the remaining original task allowance after clean worker release.
        ceiling = gov.operation_seconds(cfg, "test")
        seconds = min(ceiling, (cfg.get("operation_budgets") or {}).get(
            "test", cfg.get("check_timeout_seconds") or ceiling))
        if count:
            return None
    else:
        ceiling = min(gov.LIMITS["phase_seconds"], active["policy"]["settings"]["phase_seconds"])
        initial = cfg.get("phase_timeout_seconds") or ceiling
        seconds = min(ceiling, initial * (2 ** (count + 1)))
        if count >= 2 or seconds <= min(ceiling, initial * (2 ** count)):
            return None
    if deadline - time.time() < seconds + (phase_reserve(cfg, active) if phase == "trusted_checks" else 0):
        return None
    # Verify the retained stage and engineering result using the same restore
    # checks on the next dispatch; bind this decision to the approved task.
    stage_cfg = stage_config(cfg, cycle / "stage", base)
    if identity(snapshot(stage_cfg)) != identity(saved["target"]):
        return None
    result = cycle / (task.get("queue", "integration") + ".result.json")
    if result.is_file():
        result_hash = sha_file(result)
    elif (cycle / "staged-reuse.json").is_file():
        result_hash = load_json(cycle / "staged-reuse.json").get("result_sha256")
    else:
        return None
    if result_hash != saved.get("result_sha256"):
        return None
    return {"phase": phase, "phase_seconds": seconds, "deadline": deadline,
            "count": count + 1, "task_signature": task_signature(task), "approved_plan": plan,
            "reason": "safe QA timeout; retained candidate" if phase == "routed_qa" else
                      "safe isolated check timeout; retained candidate", "previous_cycle": cycle.name}


def check_unchanged(stage_cfg, target):
    actual = snapshot(stage_cfg)
    if not same_tree(actual, target):
        raise AgencyError("The staged tree changed during independent validation")


def release_leases(cfg, state, root, cycle_dir, env):
    """Release only recorded leases with configured identity-checked helpers."""
    active = state.get("active") or {}
    leases = active.get("leases", [])
    ok = True
    deadline = time.monotonic() + gov.operation_seconds(cfg, "cleanup")
    for i, lease in enumerate(list(leases)):
        try:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise TimeoutError("Guest cleanup budget exhausted")
            result = command({}, lease["shutdown"], Path(active["stage"]), cycle_dir / "evidence",
                             f"shutdown-{i}", env, lambda: False, timeout=min(gov.operation_seconds(cfg, "cleanup"), remaining))
            append_json(cycle_dir / "evidence" / "lease-events.jsonl",
                        {"lease": lease["id"], "event": "shutdown", "at": now(), "result": result})
            if result["exit_code"]:
                ok = False
            else:
                active["leases"].remove(lease)
                write_json(root / "state.json", state)
        except Exception as exc:
            ok = False
            append_json(cycle_dir / "evidence" / "lease-events.jsonl",
                        {"lease": lease["id"], "event": "shutdown_failed", "error": str(exc), "at": now()})
    if not ok or active.get("leases"):
        state["reconciliation_required"] = True
        write_json(root / "state.json", state)
        return False
    return True




def run_checks(cfg, state, root, cycle_dir, stage_cfg, target, base, task, should_stop, key,
               *, isolated=False, commands=None, qa_candidate=None, count_rules=None, protected_ids=None,
               continue_on_failure=False, only_indices=None, protected_test_selections=None, diagnostic_probes=None,
               replay_probes=None):
    stage = Path(stage_cfg["source_root"])
    evidence = cycle_dir / "evidence"
    evidence.mkdir(exist_ok=True)
    env = base_env(cfg, cycle_dir, stage, target, base, task)
    results = []
    commands = cfg.get(key, []) if commands is None else commands
    if isolated:
        plan_path = evidence / "project-qa-plan.json"
        candidate = qa_candidate or identity(target)
        if not plan_path.exists():
            import project_runner
            protected = project_runner.protected_commands(cfg, protected_ids) if cfg.get("protected_suite") else []
            all_commands = {f"{group}-{i}": argv for group in ("validation_commands", "test_commands")
                            for i, argv in enumerate(cfg.get(group, []))}
            all_commands.update({f"protected_commands-{i}": argv for i, (argv, _) in enumerate(protected)})
            plan = {
            "version": 2, "task_id": task["id"], "candidate": candidate,
            "files": target["files"], "commands": {},
            "contract_hash": ((state.get("active") or {}).get("contract") or {}).get("contract_hash"),
            "protected_suite": (cfg.get("protected_suite") or {}).get("sha256"),
            "configuration_sha256": project_runner.check_configuration(cfg),
            "check_artifacts": cfg.get("check_artifacts", []),
            "protected_requirement_ids": sorted(protected_ids) if protected_ids is not None else None,
            "count_rules": {f"protected_commands-{i}": rule for i, (_, rule) in enumerate(protected)}}
            if protected_test_selections:
                plan["protected_test_selections"] = {}
                for i, selection in protected_test_selections.items():
                    key_name = f"protected_commands-{i}"
                    original = plan["count_rules"][key_name]
                    if not selection or not set(selection) <= set(original["expected_tests"]):
                        raise AgencyError("Invalid protected reproduction selection")
                    plan["protected_test_selections"][key_name] = selection
                    plan["count_rules"][key_name] = dict(original, expected_tests=selection, minimum=len(selection))
                count_rules = [plan["count_rules"][f"protected_commands-{i}"] for i in range(len(commands))]
            if diagnostic_probes:
                import change_qa
                compiled = change_qa.probe_rules(cfg, diagnostic_probes, set(protected_ids))
                plan["diagnostic_probes"] = diagnostic_probes
                for j, probe in enumerate(compiled):
                    i = len(protected) + j
                    stem = f"protected_commands-{i}"
                    all_commands[stem] = commands[i]
                    plan["count_rules"][stem] = {"runner": "blackbox-unittest", "minimum": 1,
                                                 "expected_tests": [probe["identity"]], "pattern": None}
            if replay_probes:
                import change_qa
                allowed = set(protected_ids) | {p["requirement_id"] for p in replay_probes}
                compiled = change_qa.probe_rules(cfg, replay_probes, allowed)
                if not protected:
                    raise AgencyError("No protected worker for diagnostic replay")
                plan["diagnostic_probes"] = replay_probes
                plan["diagnostic_allowed_ids"] = sorted(allowed)
                for j, probe in enumerate(compiled):
                    stem = f"protected_commands-{len(protected) + j}"
                    all_commands[stem] = protected[0][0]
                    plan["count_rules"][stem] = {"runner": "blackbox-unittest", "minimum": 1,
                                                 "expected_tests": [probe["identity"]], "pattern": None}
            plan["commands"] = all_commands
            write_json(plan_path, plan)
        else:
            plan = load_json(plan_path)
        if plan["candidate"] != candidate or plan["files"] != target["files"] or plan["task_id"] != task["id"]:
            raise AgencyError("QA plan identity changed")
        for i, argv in enumerate(commands):
            if plan["commands"].get(f"{key}-{i}") != argv:
                raise AgencyError("QA command differs from frozen plan")
    batch_result = None
    for i, argv in enumerate(commands):
        if only_indices is not None and i not in only_indices:
            continue
        if should_stop():
            raise Interrupted("Control requested")
        timeout = check_budget(cfg, state, gov.operation_seconds(cfg, "test"))
        if isolated:
            stem = f"{key}-{i}"
            batch = key == "protected_commands" and only_indices is None
            if batch:
                if i % 16 == 0:
                    stems = [f"{key}-{j}" for j in range(i, min(i + 16, len(commands)))]
                    worker = [sys.executable, "-I", "-B", str(BASE / "project_runner.py"), "--config", cfg["_config_path"],
                              "--stems", ",".join(stems), "--timeout", str(max(1, timeout - 20))]
                    batch_result = command(cfg, worker, stage, evidence, f"{key}-batch-{i}", env, should_stop, timeout=timeout)
                result = dict(batch_result)
            else:
                worker = [sys.executable, "-I", "-B", str(BASE / "project_runner.py"), "--config", cfg["_config_path"],
                          "--stem", stem, "--timeout", str(max(1, timeout - 20))]
                result = command(cfg, worker, stage, evidence, stem, env, should_stop, timeout=timeout)
            if result["exit_code"] == 124 and key != "protected_commands":
                import project_runner
                receipt = project_runner.verified_check_timeout(cfg, cycle_dir, stem)
                if receipt:
                    state["active"]["check_timeout"] = receipt
                    write_json(root / "state.json", state)
                    raise TimeoutError("Isolated worker timed out after confirmed release")
            result["check_index"] = i
            result["host_stem"] = f"{key}-batch-{(i // 16) * 16}" if batch else stem
            record = evidence / (stem + ".worker.json")
            log = evidence / (stem + ".worker.log")
            if result["exit_code"] or not record.is_file() or not log.is_file():
                result["worker_error"] = True
                result["exit_code"] = result["exit_code"] or 1
            else:
                data = load_json(record)
                binding = {"candidate": candidate, "task_id": task["id"], "command": argv,
                           "plan_sha256": sha_file(plan_path)}
                if (any(data.get(key) != value for key, value in binding.items()) or data.get("worker_released") is not True
                        or (count_rules and data.get("exit_code") == 0 and (type(data.get("test_count")) is not int
                            or data["test_count"] < count_rules[i]["minimum"]
                            or data.get("expected_tests") != count_rules[i].get("expected_tests")
                            or data.get("executed_test_identities") != count_rules[i].get("expected_tests")
                            or (count_rules[i].get("runner") == "blackbox-unittest" and not data.get("candidate_calls"))))
                        or Path(data["log"]).resolve() != log.resolve() or sha_file(log) != data.get("log_sha256")):
                    raise AgencyError("Independent project check evidence differs")
                for call_index, call in enumerate(data.get("candidate_calls", [])):
                    call_log = evidence / (stem + "-call-" + str(call_index) + ".worker.log")
                    from codex_access import candidate_call_log
                    candidate_call_log(call, call_log)
                if key == "protected_commands":
                    if batch and i % 16 == 0:
                        result["host_batch_seconds"] = result.get("seconds", 0)
                    result["seconds"] = data.get("resources", {}).get("worker_seconds", 0)
                result.update(project_command=argv, exit_code=data["exit_code"], collection_error=data.get("collection_error", False),
                              integrity_error=data.get("integrity_error"), command_exit_code=data.get("command_exit_code", data["exit_code"]),
                              test_count=data.get("test_count"), candidate_calls=data.get("candidate_calls", []),
                              worker_record=str(record), worker_record_sha256=sha_file(record),
                              worker_log=str(log), worker_log_sha256=sha_file(log),
                              **{k: data[k] for k in ("pytest_report", "pytest_report_sha256", "generated_outputs") if k in data})
        else:
            result = command(cfg, argv, stage, evidence, f"{key}-{i}", env, should_stop, timeout=timeout)
        results.append(result)
        if key != "protected_commands":
            check_unchanged(stage_cfg, target)
        if result["exit_code"] and not continue_on_failure:
            break
    if key == "protected_commands":
        check_unchanged(stage_cfg, target)
    write_json(evidence / f"{key}.json", {"source_id": target["source_id"], "tree_id": target["tree_id"],
                                         "task_id": task["id"], "results": results,
                                         "requested_count": len(commands), "executed_count": len(results),
                                         "unexecuted_count": len(commands) - len(results)})
    return results, env


def run_fixture_checks(cfg, state, root, cycle_dir, stage_cfg, target, base, task, should_stop):
    results, _ = run_checks(cfg, state, root, cycle_dir, stage_cfg, target, base, task, should_stop,
                            "test_commands", isolated=False)
    return results

def qa_disposition(status, failed, results):
    """A reviewer cannot override a failed or unavailable project check."""
    if failed and status == "pass":
        return "blocked" if any(r.get("worker_error") for r in results) else "fail"
    return status



def durable_copy(source, dest):
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_name(dest.name + "." + uuid.uuid4().hex + ".tmp")
    try:
        with Path(source).open("rb") as src, tmp.open("xb") as dst:
            shutil.copyfileobj(src, dst)
            dst.flush()
            os.fsync(dst.fileno())
        shutil.copystat(source, tmp)
        os.replace(tmp, dest)
    finally:
        tmp.unlink(missing_ok=True)


def promote(cfg, state, root, cycle_dir, base, target, stage, task, proof, should_stop):
    started = time.monotonic()
    try:
        return _promote(cfg, state, root, cycle_dir, base, target, stage, task, proof, should_stop)
    finally:
        gov.atomic(cycle_dir / "promotion-metrics.json", {"seconds": round(time.monotonic() - started, 3)})


def authorized_change_rows(cfg, base, target, task):
    """Construct the same authorized change records for review and promotion."""
    import adapter
    from project_scope import canonical_scope, matches
    names = snapshot_changes(base, target)
    if any(adapter.excluded_source_path(name, cfg.get("source_excludes", [])) for name in names):
        raise AgencyError("Change to excluded supervisor tooling")
    try:
        scope = canonical_scope(task["scope"])
    except ValueError as exc:
        raise AgencyError(str(exc)) from exc
    if any(not matches(name, scope) for name in names):
        raise AgencyError("Change outside the authorized task scope")
    rows = [{"path": name, "before": base["files"].get(name), "after": target["files"].get(name)} for name in names]
    if os.name != "nt":
        for row in rows:
            row.update(before_mode=base.get("executable_modes", {}).get(row["path"], 0),
                       after_mode=target.get("executable_modes", {}).get(row["path"], 0))
    return rows


def executable_mode_matches(path, expected):
    return os.name == "nt" or not path.is_file() or path.stat().st_mode & 0o111 == expected


def _promote(cfg, state, root, cycle_dir, base, target, stage, task, proof, should_stop):
    if pending_worker_records(root):
        raise AgencyError("Unreleased worker boundaries require reconciliation before promotion")
    # The original is never changed until all evidence has been independently checked.
    current = snapshot(cfg)
    if (identity(current) != identity(base) or current["files"] != base["files"]
            or current.get("git_modes") != base.get("git_modes")):
        raise AgencyError("Original source changed before promotion; refusing to overwrite it")
    from inventory import matches_file
    entries = authorized_change_rows(cfg, base, target, task)
    journal = cycle_dir / "promotion.json"
    src = Path(cfg["source_root"])
    backup = cycle_dir / "backup"
    # Check every destination before the first write. Ignored user files are
    # absent from the inventory and must never be overwritten.
    for entry in entries:
        if should_stop():
            raise Interrupted("Stopped before promotion")
        name, old, new = entry["path"], entry["before"], entry["after"]
        original = safe_path(src, name)
        if not matches_file(original, old):
            raise AgencyError(f"Destination conflicts with existing work: {name}")
        if not executable_mode_matches(original, entry.get("before_mode", 0)):
            raise AgencyError(f"Destination executable mode changed: {name}")
        staged = safe_path(stage, name)
        if new is not None and not matches_file(staged, new):
            raise AgencyError(f"Staged file changed before promotion: {name}")
    added = [entry["path"] for entry in entries if entry["path"] not in base["files"] and entry["after"] is not None]
    if cfg["mode"] == "project" and added and (src / ".git").exists():
        query = cycle_dir / "git-ignore-input.bin"
        query.write_bytes(b"".join(n.encode("utf-8", "surrogateescape") + b"\0" for n in added))
        code = run_owned(["git", "--no-optional-locks", "-C", str(src), "check-ignore", "-z", "--stdin"],
                         cwd=src, stdin_path=query, stdout_path=cycle_dir / "git-ignore.out",
                         stderr_path=cycle_dir / "git-ignore.err",
                         env=dict(child_environment(), GIT_OPTIONAL_LOCKS="0"), should_stop=should_stop)
        if code == 0:
            raise AgencyError("Promotion would create ignored files; choose a tracked location")
        if code != 1:
            raise AgencyError("Could not check Git ignore rules before promotion")
    for entry in entries:
        name, old = entry["path"], entry["before"]
        original = safe_path(src, name)
        if old is not None:
            if not matches_file(original, old):
                raise AgencyError(f"Original changed before backup: {name}")
            durable_copy(original, safe_path(backup, name))
    journal_record = {"base": identity(base), "target": {"source_id": target["source_id"], "tree_id": target["tree_id"]},
                      "entries": entries}
    if state.get("version") == 2:
        journal_record.update(operation_id=state["pending_operation"]["operation_id"],
                              candidate_manifest_sha256=proof["manifest_sha256"],
                              proof_sha256=sha_file(Path(proof["proof_path"])))
    write_json(journal, dict(journal_record, status="pending", at=now()))
    state["active"]["phase"] = "promotion"
    state["active"]["journal"] = str(journal)
    state["reconciliation_required"] = True
    if state.get("version") == 2:
        from supervisor.sprint_state import commit
        saved = commit(root / "state.json", state, state["generation"])
        state.clear()
        state.update(saved)
    else:
        write_json(root / "state.json", state)
    for entry in entries:
        if should_stop():
            raise Interrupted("Stopped during promotion; reconcile the journal")
        name, old, new = entry["path"], entry["before"], entry["after"]
        original = safe_path(src, name)
        if not matches_file(original, old):
            raise AgencyError(f"Original changed during promotion: {name}")
        if not executable_mode_matches(original, entry.get("before_mode", 0)):
            raise AgencyError(f"Original executable mode changed during promotion: {name}")
        if new is None:
            original.unlink()
        else:
            staged = safe_path(stage, name)
            if not matches_file(staged, new):
                raise AgencyError(f"Staged file changed during promotion: {name}")
            if not executable_mode_matches(staged, entry.get("after_mode", 0)):
                raise AgencyError(f"Staged executable mode changed during promotion: {name}")
            durable_copy(staged, original)
    actual = snapshot(cfg)
    # The pointer still refers to the previous candidate at this point.
    if not same_tree(actual, target) or actual.get("git_modes") != target.get("git_modes"):
        raise AgencyError("Post-promotion tree differs from validated tree")
    if proof:
        pointer = {k: proof[k] for k in ("source_id", "tree_id", "candidate_id", "manifest_sha256", "identity_file", "proof_path")}
        write_json(root / "current-candidate.json", pointer)
    write_json(journal, dict(journal_record, status="committed", at=now()))
    state["reconciliation_required"] = False
    return identity(snapshot(cfg))


def change_manifest(cfg, cycle_dir, base, target, stage, task):
    import difflib
    try:
        rows = authorized_change_rows(cfg, base, target, task)
    except AgencyError as exc:
        raise Rejected(str(exc), block=True) from exc
    write_json(cycle_dir / "changes.json", {"base": identity(base), "target": identity(target), "files": rows})
    source = Path(cfg["source_root"])
    with (cycle_dir / "changes.patch").open("w", encoding="utf-8", newline="\n") as patch:
        for row in rows:
            n = row["path"]
            if row.get("before_mode") != row.get("after_mode"):
                patch.write(f"Executable mode {n}: {row['before_mode']:o} -> {row['after_mode']:o}\n")
            old = safe_path(source, n)
            new = safe_path(stage, n)
            try:
                if (old.is_file() and old.stat().st_size > 2_000_000) or (new.is_file() and new.stat().st_size > 2_000_000):
                    raise ValueError("large")
                a = old.read_text(encoding="utf-8").splitlines(keepends=True) if row["before"] else []
                b = new.read_text(encoding="utf-8").splitlines(keepends=True) if row["after"] else []
                patch.writelines(difflib.unified_diff(a, b, fromfile="a/" + n, tofile="b/" + n))
            except (UnicodeError, ValueError):
                patch.write(f"Binary or large file {n}: {row['before']} -> {row['after']}\n")
    return rows


def record_engineer_handoff(cycle_dir, task, result, base, target, cfg=None):
    """Host-owned candidate facts and model claims are recorded separately."""
    changes = cycle_dir / "changes.json"
    dispositions = result.get("requirement_dispositions")
    actual = load_json(changes)["files"]
    changed = {row["path"] for row in actual}
    ids = set(task.get("requirement_ids", []))
    if dispositions is not None:
        if (len(dispositions) != len(ids) or {row["id"] for row in dispositions} != ids
                or any(not set(row["files"]) <= changed for row in dispositions)):
            raise Rejected("Engineer dispositions differ from assigned requirements or actual changes", block=True)
        if cfg:
            from onboarding_stages import task_references
            context = task_references(cfg, task) or {}
            allowed = {r["id"]: set(r["requirements"]) for r in context.get("references", [])}
            if any(any(rid not in allowed or row["id"] not in allowed[rid] for rid in row["references"])
                   for row in dispositions):
                raise Rejected("Engineer cited a reference outside its assigned requirement", block=True)
    write_json(cycle_dir / "engineer-handoff.json", {
        "version": 2 if dispositions is not None else 1,
        "requirement_dispositions": dispositions, "observed_changed_files": actual, "task_id": task["id"], "requirement_ids": task.get("requirement_ids", []),
        "baseline": identity(base), "candidate": identity(target),
        "changes": {"path": str(changes), "sha256": sha_file(changes)},
        "reported_changes": result.get("changes", []),
        "reported_verification": [{"request": claim, "disposition": "agent_reported"}
                                  for claim in result.get("tests", [])],
        "discoveries": result.get("discoveries", []),
        "acceptance": "pending independent evidence"})


def unique_ids(items, key):
    values = [x[key] for x in items]
    if len(values) != len(set(values)):
        raise AgencyError(f"Duplicate {key} in structured output")
    return values


def record_research(research, stage, task, references, cycle_dir, cfg=None):
    sources = research["sources"]
    if len(sources) > 6 or (not sources and not research.get("recommendation", "").strip()):
        raise AgencyError("Reference research needs up to six local source files or an unresolved finding")
    allowed, roots = set(), []
    lineage = task.get("lineage") or {}
    sealed = lineage.get("evidence_sha256", {})
    for name in [*task.get("evidence", []), *references]:
        p = Path(name)
        if p.is_absolute() and p.is_file():
            if lineage and name in task.get("evidence", []):
                if name not in sealed or sha_file(p) != sealed[name]:
                    raise AgencyError("Linked research evidence changed")
            allowed.add(p.resolve())
        elif p.is_absolute() and p.is_dir():
            roots.append(p.resolve())
    # The protected suite is a separately pinned, read-only QA input. Allow
    # its verified files when cited in prior independent failure evidence.
    suite = (cfg or {}).get("protected_suite")
    if suite and any(Path(s["path"]).is_absolute() and
                     Path(s["path"]).resolve().is_relative_to(Path(suite["root"]).resolve())
                     for s in sources):
        from inventory import verify_inventory
        roots.append(verify_inventory(suite["root"], suite["manifest"], suite["sha256"]))
    records, seen = [], set()
    for source in sources:
        name = source["path"]
        p = Path(name)
        if p.is_absolute():
            p = p.resolve()
            if (not p.is_relative_to(stage.resolve()) and p not in allowed
                    and not any(p.is_relative_to(root) for root in roots)):
                raise AgencyError("Research cited an unlisted external file")
        else:
            p = safe_path(stage, name).resolve()
        if not p.is_file() or p in seen:
            raise AgencyError("Research cited a missing or duplicate file")
        seen.add(p)
        records.append({"path": str(p), "sha256": sha_file(p), "observation": source["observation"]})
    write_json(cycle_dir / "research-sources.json", {"sources": records,
                                                     "recommendation": research["recommendation"]})
    return research


def check_reference_revisions(cfg, cycle_dir, should_stop, phase):
    """Verify pinned reference HEADs using read-only Git commands."""
    for i, (root, expected) in enumerate(sorted(cfg.get("reference_revisions", {}).items())):
        out = cycle_dir / f"reference-{i}-{phase}.out"
        err = cycle_dir / f"reference-{i}-{phase}.err"
        code = run_owned(["git", "--no-optional-locks", "-C", root, "rev-parse", "--verify", "HEAD"],
                         cwd=cycle_dir, stdin_path=None, stdout_path=out, stderr_path=err,
                         env=dict(child_environment(), GIT_OPTIONAL_LOCKS="0"), should_stop=should_stop, timeout=30)
        if code or out.read_text(encoding="ascii", errors="replace").strip() != expected:
            raise AgencyError(f"Reference HEAD differs from its pinned revision: {root}")
        status = cycle_dir / f"reference-{i}-{phase}.status"
        code = run_owned(["git", "--no-optional-locks", "-C", root, "status", "--porcelain", "--untracked-files=all"],
                         cwd=cycle_dir, stdin_path=None, stdout_path=status, stderr_path=err,
                         env=dict(child_environment(), GIT_OPTIONAL_LOCKS="0"), should_stop=should_stop, timeout=30)
        if code or status.read_bytes().strip():
            raise AgencyError(f"Pinned reference has uncommitted content: {root}")


def check_verdict(result, ids, label):
    if len(result["finding_ids"]) != len(set(result["finding_ids"])) or set(result["finding_ids"]) != set(ids):
        raise AgencyError(f"{label} finding IDs do not match the assigned findings")
    return result["verdict"] == "accept"


def previous_failed_qa(root, state, task_id, base):
    """Return only a failed QA record for this task on the current source."""
    for rejection in reversed(state.get("rejections", [])):
        if rejection.get("task_id") != task_id or not rejection.get("reason", "").startswith("Independent QA fail:"):
            continue
        cycle = rejection.get("cycle_id", "")
        if not re.fullmatch(r"cycle-\d{6}-[0-9a-f]{8}", cycle):
            continue
        path = root / "runs" / cycle / "evidence/qa-decision.json"
        if path.is_file():
            record = load_json(path)
            candidate = record.get("candidate", {})
            previous_base = load_json(path.parent.parent / "base.json")
            target = load_json(path.parent.parent / "target.json")
            if (record.get("task_id") == task_id and record.get("status") == "fail"
                    and all(previous_base.get(k) == base[k] and candidate.get(k) == target.get(k)
                            for k in ("source_id", "tree_id"))):
                return path
    return None


def revalidation_evidence_gap(state, task_id, tree_id):
    """Return the latest same-baseline independent evidence gap for this task."""
    last = next((r for r in reversed(state.get("rejections", []))
                 if r.get("task_id") == task_id and r.get("baseline") == tree_id), {})
    reason = last.get("reason", "")
    return reason if reason.startswith(("Independent QA evidence insufficient:",
                                        "Independent QA observation selection:")) else None


def task_signature(task):
    identity_fields = {"_agency_verified", "_agency_revalidate", "_agency_verify_existing", "_agency_evidence_repair", "_agency_history", "_agency_budget_key", "_agency_stage_only", "_agency_prerequisite_ready", "_agency_prerequisite", "_agency_redesign_investigation", "_agency_design_continuation", "candidate_id", "candidate_source_sha256", "candidate_manifest_sha256"}
    stable = {k: v for k, v in task.items() if k not in identity_fields}
    return hashlib.sha256(json.dumps(stable, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def committed_journal_matches(journal, checkpoint):
    return (journal.get("status") == "committed"
            and all(journal.get("target", {}).get(k) == checkpoint[k] for k in ("source_id", "tree_id")))


def recover_committed_acceptance(cfg, root, state, current, active, directory):
    """Settle a committed, independently verified promotion without rerunning work."""
    import routed
    import qa_coverage
    import qa_oversight
    import isolated_worker
    intent_path = directory / "acceptance-intent.json"
    if (not intent_path.is_file() or not active.get("journal") or active.get("leases")
            or isolated_worker.pending(directory) or directory.resolve().parent != (root / "runs").resolve()):
        return False
    try:
        intent = load_json(intent_path)
        journal_path = Path(active["journal"]).resolve()
        if journal_path != directory.resolve() / "promotion.json":
            return False
        journal = load_json(journal_path)
        checkpoint = identity(current)
        task = intent["task"]
        if (not committed_journal_matches(journal, checkpoint) or journal.get("base") != intent["baseline"]
                or intent["baseline"] != active["base"] or intent["checkpoint"] != checkpoint
                or intent["contract_hash"] != active["contract"]["contract_hash"]
                or intent["task_signature"] != task_signature(task) or intent["gate"] != routed.gate_identity(cfg)):
            return False
        ledger_path = root / "requirements.json"
        ledger = load_json(ledger_path)
        if gov.digest(ledger) == intent["ledger_before"]:
            routed.record_promotion(cfg, root, ledger, checkpoint, intent["verification_hash"],
                                    intent["ids"], intent["gate"], persist=False)
        if gov.digest(ledger) != intent["ledger_after"]:
            return False
        baseline_update = intent.get("baseline_update")
        if baseline_update:
            import baseline_observation
            previous = load_json(root / "unittest-baseline.json")
            previous_digest = gov.digest(previous)
            if (previous_digest not in (baseline_update["before"], baseline_update["after"])
                    or gov.digest(baseline_update["record"]) != baseline_update["after"]
                    or baseline_update["record"]["checkpoint"] != checkpoint):
                return False
            baseline_observation.verify_evidence(sys.modules[__name__], baseline_update["record"])
        validation = intent["validation"]
        if "independent_qa" in validation:
            validation["completion_binding"] = qa_oversight.completion_binding(cfg, ledger, checkpoint)
        decision = {"task_id": task["id"], "test_id": task.get("test_id") or task["id"],
                    "outcome": "accepted", "cycle_id": directory.name, "checkpoint": checkpoint,
                    "proof_path": str(directory), "task_signature": intent["task_signature"], "validation": validation}
        lineage = task.get("lineage")
        parent_decision = dict(decision, task_id=lineage["parent_task"], test_id=lineage["parent_task"],
                               task_signature=lineage["parent_signature"]) if lineage else None
        settled = {old["task_id"] for old in state["decisions"]
                   if old.get("cycle_id") == directory.name and old.get("outcome") == "accepted"}
        additions = [d for d in (parent_decision, decision) if d and d["task_id"] not in settled]
        provisional = dict(state, decisions=[*state["decisions"], *additions], checkpoint=checkpoint)
        qa_coverage.build(sys.modules[__name__], cfg, root, provisional, ledger, checkpoint, intent["gate"])
    except (OSError, ValueError, KeyError, TypeError, AgencyError):
        return False
    gov.atomic(ledger_path, ledger)
    if baseline_update and previous_digest == baseline_update["before"]:
        baseline_observation.archive(root, previous)
        gov.atomic(root / "unittest-baseline.json", baseline_update["record"])
    state["decisions"].extend(dict(d, generation=state.get("generation", 0)) for d in additions)
    state["checkpoint"] = checkpoint
    if "git_modes" in current:
        state["checkpoint_git_modes"] = current["git_modes"]
    state.setdefault("queue", {})["requirements"] = routed.lifecycle_summary(ledger)
    state["last_result"] = dict(decision, recovered=True)
    state["reconciliation_required"] = False
    if qa_oversight.policy(cfg)["mode"] == "asynchronous":
        qa_oversight.initialize(state, current)
        qa_oversight.accepted(state, checkpoint, current["files"], task,
                              max(0, time.time() - active.get("started_epoch", time.time())))
    write_json(directory / "result.json", state["last_result"])
    write_json(root / "state.json", state)
    gov.finish(root, active, "accepted", "Recovered committed independently verified promotion")
    state["active"] = None
    state["status"] = "interrupted"
    write_json(root / "state.json", state)
    return True


def recover_stale(cfg, state, root, current):
    active = state.get("active")
    if not active:
        return
    bound = active.get("contract")
    current_task = gov.attempt_state(root, bound["attempt_id"]) if bound else None
    directory = Path(active.get("directory", ""))
    if directory.is_dir() and directory.resolve().is_relative_to((root / "runs").resolve()):
        for path in directory.glob("*.events.jsonl"):
            register_observed(path, root, directory.name, path.name.removesuffix(".events.jsonl"))
    if current_task == "validating" and recover_committed_acceptance(cfg, root, state, current, active, directory):
        return
    # A durable acceptance and matching checkpoint settle a completed cycle
    # even if the coordinator stopped before recording its final history event.
    last = state.get("last_result") or {}
    decision = state["decisions"][-1] if state["decisions"] else {}
    accepted = (last.get("outcome") == decision.get("outcome") == "accepted"
                and last.get("cycle_id") == decision.get("cycle_id") == active.get("cycle_id")
                and decision.get("checkpoint") == state.get("checkpoint") == identity(current))
    if (accepted and current_task in ("validating", "accepted") and not state["reconciliation_required"]
            and not active.get("leases")):
        import isolated_worker
        journal = load_json(active["journal"]) if active.get("journal") else None
        if not isolated_worker.pending(directory) and (journal is None or committed_journal_matches(journal, current)):
            gov.finish(root, active, "accepted", "Independent checks and promotion passed")
            state["active"] = None
            state["status"] = "interrupted"
            write_json(root / "state.json", state)
            return
    if current_task and gov.TRANSITIONS[current_task]:
        gov.finish(root, active, "quarantined" if active.get("leases") or active.get("journal")
                   else "interrupted", "Previous owner ended before cycle boundary")
    state["last_result"] = {"outcome": "interrupted", "reason": "Previous supervisor ended before the cycle boundary",
                            "cycle_id": active.get("cycle_id"), "at": now()}
    state["status"] = "interrupted"
    if uncertain_effects(active) or state.get("checkpoint") != identity(current):
        state["reconciliation_required"] = True
    else:
        state["active"] = None
    write_json(root / "state.json", state)


def runs_signature(runs):
    try:
        st = runs.stat()
        return (st.st_dev, st.st_ino, st.st_mtime_ns, st.st_ctime_ns)
    except FileNotFoundError:
        return None


def create_cycle(path):
    """Register an owned directory without enumerating historical runs."""
    path = Path(path)
    runs = path.parent.resolve()
    index = _worker_indexes.get(runs.parent)
    before = runs_signature(runs)
    path.mkdir(parents=True)
    if index is not None:
        if index["signature"] == before:
            index["signature"] = runs_signature(runs)
        else:
            index["signature"] = None
        index["new"].add(path.resolve())


def pending_worker_records(root):
    """Index quiescent cycles; unresolved boundaries are always rechecked."""
    import isolated_worker
    root = Path(root).resolve()
    runs = root / "runs"
    if not runs.exists():
        _worker_indexes.pop(root, None)
        return []
    signature = runs_signature(runs)
    index = _worker_indexes.setdefault(root, {"signature": None, "known": set(), "unresolved": {}, "new": set()})
    unresolved, known, new = index["unresolved"], index["known"], index["new"]
    if index["signature"] != signature:
        cycles = {p for p in runs.iterdir() if p.is_dir()}
        known.intersection_update(cycles)
        if not set(unresolved) <= cycles:
            raise AgencyError("An unresolved worker cycle disappeared; reconcile before continuing")
        index["signature"] = signature
        new.clear()
    else:
        cycles = set(unresolved) | new
    state_path = root / "state.json"
    state = load_json(state_path) if state_path.exists() else {}
    active = [state.get("active") or {}, (state.get("independent_qa") or {}).get("active") or {},
              *((c.get("active") or {}) for c in state.get("engineering_claims", {}).values())]
    live = {Path(a["directory"]).resolve() for a in active if a.get("directory")}
    cycles.update(p for p in live if p.parent == runs and p.is_dir())
    new.update(cycles & live)
    known.difference_update(live)
    inspect = (cycles - known) | set(unresolved)
    records = []
    for cycle in inspect:
        if any(not path.is_file() for path in unresolved.get(cycle, [])):
            raise AgencyError("An unresolved worker boundary disappeared; reconcile before continuing")
        found = isolated_worker.pending(cycle)
        if found:
            unresolved[cycle] = found
            known.discard(cycle)
        else:
            unresolved.pop(cycle, None)
            if cycle not in live:
                known.add(cycle)
        records.extend(found)
    new.difference_update(inspect - live)
    # A live oversight worker owns only its immutable audit copy. Its temporary
    # boundaries cannot affect promotion; abandoned boundaries still require
    # reconciliation on the next check.
    import qa_oversight
    audit = qa_oversight.owned_cycle(root)
    return sorted(p for p in set(records) if not audit or not p.is_relative_to(audit))


def uncertain_effects(active):
    import isolated_worker
    return bool(active.get("leases") or active.get("journal") or
                (active.get("directory") and isolated_worker.pending(active["directory"])))




def print_summary(state, signal_value):
    last = state.get("last_result") or {}
    active = state.get("active") or {}
    return {"status": state["status"], "control": signal_value, "cycle": state["cycle"],
            "claims": {tid: {"state": claim["state"], "cycle": claim["active"]["cycle_id"]}
                       for tid, claim in state.get("engineering_claims", {}).items()},
            "recent_acceptances": [{k: d.get(k) for k in ("task_id", "cycle_id", "proof_path")}
                                   for d in state["decisions"][-5:]],
            "recent_rejections": state.get("rejections", [])[-5:],
            "phase": active.get("phase"), "workers": active.get("workers", []), "task": active.get("task_id"),
            "checkpoint": state.get("checkpoint"), "accepted": sum(d.get("outcome") == "accepted" for d in state["decisions"]),
              "rejected": len(state.get("rejections", [])),
            "failed_fixes": sum(a.get("outcome") == "failed" for rows in state["attempts"].values() for a in rows),
            "queue": state.get("queue", {}),
            "task_blocks": state["task_blocks"],
            "escalated": [k for k, b in state["task_blocks"].items() if b.get("permanent")],
            "leases": [g["id"] for g in active.get("leases", [])],
            "reconciliation_required": state["reconciliation_required"], "last_result": last}


def sprint_metrics(cfg, root, active, cycle_dir):
    rows = gov.attempt_events(root, cycle_dir.name)
    usage = [row["usage"] for row in rows if row["event"] == "phase_finished" and row.get("usage")]
    metrics = {"seconds": round(time.time() - active["started_epoch"], 3),
               "target_seconds": cfg.get("sprint_target_seconds", 900),
               "model_calls": sum(row["event"] == "phase_started" for row in rows)}
    phase_starts, phase_seconds = {}, {}
    from datetime import datetime
    for row in rows:
        if row["event"] == "phase_started":
            phase_starts[row["phase"]] = datetime.fromisoformat(row["at"]).timestamp()
        elif row["event"] == "phase_finished" and row.get("phase") in phase_starts:
            phase = row["phase"]
            duration = datetime.fromisoformat(row["at"]).timestamp() - phase_starts[phase]
            phase_seconds[phase] = round(max(0, duration), 3)
    if phase_seconds:
        metrics["phase_seconds"] = phase_seconds
    stage_metrics = cycle_dir / "stage-metrics.json"
    if stage_metrics.is_file():
        metrics["staging"] = load_json(stage_metrics)
    resources = {}
    for path in (cycle_dir / "evidence").glob("*.worker.json"):
        for key, value in load_json(path).get("resources", {}).items():
            if isinstance(value, (int, float)):
                resources[key] = resources.get(key, 0) + value
    if resources:
        metrics["worker_resources"] = resources
    batch_resources = {}
    for path in (cycle_dir / "evidence").glob("*.batch-metrics.json"):
        for key, value in load_json(path).items():
            if type(value) in (int, float):
                batch_resources[key] = batch_resources.get(key, 0) + value
    if batch_resources:
        metrics["batch_resources"] = batch_resources
    promotion = cycle_dir / "promotion-metrics.json"
    if promotion.is_file():
        metrics["promotion_seconds"] = load_json(promotion)["seconds"]
    import check_measurements
    metrics.update(check_measurements.summarize(
        load_json(path) for path in (cycle_dir / "evidence").glob("*_commands.json")))

    for key in ("input_tokens", "cached_input_tokens", "output_tokens"):
        values = [row[key] for row in usage if key in row]
        metrics[key] = sum(values) if values else None
    proposal = cycle_dir / "engineering-proposal.json"
    if proposal.is_file():
        provenance = load_json(proposal)
        previous = provenance["metrics"]
        metrics["serial_verification_seconds"] = metrics["seconds"]
        metrics["proposal_wait_seconds"] = provenance.get("proposal_wait_seconds")
        metrics["seconds"] = round(time.time() - provenance["started_epoch"], 3)
        metrics["engineering_seconds"] = previous["seconds"]
        metrics["model_calls"] += previous["model_calls"]
        for key in ("input_tokens", "cached_input_tokens", "output_tokens"):
            if previous.get(key) is not None:
                metrics[key] = (metrics[key] or 0) + previous[key]
    return metrics


def run_agency(cfg, root, state, resume, limit, continuous=False, poll=15):
    return _dispatch_agency(cfg, root, state, resume, limit, continuous, poll)


def _dispatch_agency(cfg, root, state, resume, limit, continuous=False, poll=15):
    from supervisor.sprint_loop import run
    if cfg.get("profile_version") != 2:
        raise AgencyError("Legacy profile requires its compatible pinned Supervisor v0.3.x release or reviewed migrate-v03 conversion")
    profile = load_json(cfg["_config_path"]) if cfg.get("_config_path") else cfg
    return run(dict(profile, **({"_config_path": cfg["_config_path"]} if cfg.get("_config_path") else {})),
               cycles=limit, resume=resume)


def idle_signature(cfg, root, *, native_resources_only=False):
    """Cheap metadata detector. Dispatch still requires a complete snapshot."""
    import adapter
    paths = []
    if not native_resources_only:
        source = Path(cfg["source_root"])
        names = adapter.source_names(cfg)
        paths.extend(source / name for name in names)
        paths.extend(Path(cfg[key]) for key in ("_config_path", "tasks_file", "requirements_file") if cfg.get(key))
        paths.extend(Path(b["receipt"]) for bindings in (cfg.get("task_prerequisites") or {}).values() for b in bindings)
        paths.extend(root.glob("*.json"))
        # Native receipts can arrive while the coordinator is idle.
        paths.extend((root / "native-qa").glob("*.json"))
        paths.extend((root / "runs").glob("*/evidence/native-verification.json"))
        binding = cfg.get("approved_plan") or {}
        if binding.get("path"):
            paths.append(Path(binding["path"]))
        worker = cfg.get("execution_worker") or {}
        suite = cfg.get("protected_suite") or {}
        roots = [Path(item["root"]) for item in (worker, suite) if item.get("root")]
        roots.extend(Path(item["root"]) for item in worker.get("toolchains", []))
        qa = cfg.get("project_qa") or {}
        roots.extend(Path(item["path"]) for item in qa.get("read_roots", []))
        paths.extend(Path(item["path"]) for item in qa.get("system_tools", []))
        for item in cfg.get("locked_dependencies", []):
            paths.extend((Path(item["cache_manifest"]), Path(item["cache"])))
        if qa.get("scratch_root"):
            paths.append(Path(qa["scratch_root"]))
        for tree in set(roots):
            for directory, dirs, files in os.walk(tree, followlinks=False):
                paths.extend(Path(directory) / name for name in dirs + files)
    native_install = (cfg.get("native_qa") or {}).get("install_root")
    if native_install:
        paths.append(Path(native_install) / "capabilities.json")
        from native_qa.integration import desktop_resource_paths
        for platform, recipe in cfg["native_qa"].get("builds", {}).items():
            if platform in ("windows", "linux"):
                try:
                    paths.extend(desktop_resource_paths(recipe))
                except (KeyError, TypeError):
                    pass
    result = []
    for path in sorted(set(paths), key=str):
        try:
            stat = path.lstat()
            result.append((str(path), stat.st_size, stat.st_mtime_ns, stat.st_mode))
        except FileNotFoundError:
            result.append((str(path), None))
    return gov.digest(result)


def final_verification_task(cfg, root, state, current, packet):
    raise AgencyError("Legacy task, role or policy execution requires its compatible pinned v0.3.x release")


def retained_evidence(cycle, *, local=True, required=()):
    """Current retained proof hashes; no unmeasured state is admitted."""
    paths = {"qa_checkpoint_sha256": "qa-checkpoint.json", "staged_candidate_sha256": "staged-candidate.json"}
    if local:
        paths.update(local_verification_sha256="evidence/local-verification.json",
                     local_request_selection_sha256="evidence/local-request-selection.json")
    return {key: sha_file(path) for key, name in paths.items()
            if (path := cycle / name).is_file() or key in required}


def finish_failed_cycle(cfg, root, state, cycle_dir, active, result, disposition, reason):
    """Retain the same failed-cycle evidence across rejection and timeout paths."""
    result["sprint_metrics"] = sprint_metrics(cfg, root, active, cycle_dir)
    state["last_result"] = result
    state["rejections"].append(result)
    write_json(cycle_dir / "result.json", result)
    gov.finish(root, active, disposition, reason)


# The v0.3.x scheduler remains in the pinned compatible release.


@contextlib.contextmanager
def ownership(cfg, root):
    # Different configurations in this installation cannot own the same source.
    canonical = os.path.normcase(str(Path(cfg["source_root"]).resolve()))
    key = hashlib.sha256(canonical.encode("utf-8")).hexdigest()
    default_lock_root = Path(os.environ.get("LOCALAPPDATA", Path.home() / ".local" / "share")) / "Supervisor" / "locks"
    lock_root = Path(cfg.get("ownership_lock_root", default_lock_root))
    with Lock(lock_root / (key + ".lock")), Lock(root / "agency.lock"):
        yield


def reconcile(cfg, root, state):
    if cfg.get("profile_version") != 2:
        raise AgencyError("Legacy reconciliation requires its compatible pinned v0.3.x release")
    from supervisor.sprint_loop import reconcile as reconcile_v2
    profile = load_json(cfg["_config_path"]) if cfg.get("_config_path") else cfg
    return reconcile_v2(profile, acknowledge=True)


def in_windows_job():
    if os.name != "nt":
        return False
    import ctypes
    from ctypes import wintypes
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.GetCurrentProcess.restype = wintypes.HANDLE
    kernel.IsProcessInJob.argtypes = [wintypes.HANDLE, wintypes.HANDLE, ctypes.POINTER(wintypes.BOOL)]
    result = wintypes.BOOL()
    if not kernel.IsProcessInJob(kernel.GetCurrentProcess(), None, ctypes.byref(result)):
        raise ctypes.WinError(ctypes.get_last_error())
    return bool(result.value)


def launch_outside_windows_job(root):
    """Start the coordinator outside a containing job before taking ownership."""
    if os.environ.get("SUPERVISOR_JOB_RELAUNCH") == "1":
        raise AgencyError("Supervisor breakaway did not leave the containing Windows job")
    flags = 0x01000000 | subprocess.CREATE_NEW_PROCESS_GROUP
    try:
        process = subprocess.Popen([sys.executable, "-B", str(Path(__file__).resolve()), *sys.argv[1:]],
                                   creationflags=flags, env=dict(os.environ, SUPERVISOR_JOB_RELAUNCH="1"))
    except OSError as exc:
        raise AgencyError("Containing Windows job does not permit breakaway; launch in an independent terminal") from exc
    try:
        return process.wait()
    except KeyboardInterrupt:
        signal_control(root, "stop")
        return process.wait()


def require_quiescent_recovery(root, state, operation):
    if (state.get("active") or state.get("reconciliation_required") or state.get("engineering_claims")
            or (state.get("independent_qa") or {}).get("active") or pending_worker_records(root)):
        raise AgencyError("Finish or reconcile active work before " + operation)


def recover_guest_timeout(cfg, root, state, task_id, rejection_hash, selection_timeout=None,
                          observations_file=None, observations_hash=None):
    """Reopen a reviewed, candidate-matched verification-only guest-selection timeout."""
    require_quiescent_recovery(root, state, "timeout recovery")
    if cfg.get("native_qa") and (root / "native-qa/native.sqlite").is_file():
        from native_qa.integration import manager, policy
        from native_qa import capacity
        owned = manager(root, policy(cfg), readonly=True)
        if owned.status()["leases"] or capacity.owned(owned.root):
            raise AgencyError("Reconcile the profile's native leases and capacity before timeout recovery")
    if selection_timeout is not None and (type(selection_timeout) is not int or not 30 <= selection_timeout <= gov.LIMITS["phase_seconds"]):
        raise AgencyError("Reviewed selection timeout must fit the existing phase limit")
    block = state["task_blocks"].get(task_id, {})
    if not block.get("reason", "").startswith("Task budget exhausted:"):
        raise AgencyError("Task has no recorded timeout block")
    task = next((t for t in load_json(Path(cfg["tasks_file"])) if t["id"] == task_id), None)
    if not task or not task.get("verification_only"):
        raise AgencyError("Guest timeout recovery requires an approved verification-only task")
    approved = cfg.get("approved_plan")
    if not approved:
        raise AgencyError("Guest timeout recovery requires an approved plan")
    import approved_plan
    approved_plan.verify_profile(cfg)
    if block.get("tree_id") != snapshot(cfg)["tree_id"]:
        raise AgencyError("Candidate changed since timeout; use reviewed revision or reconciliation")
    rejection = next((r for r in reversed(state["rejections"]) if r.get("task_id") == task_id), None)
    if not rejection or not re.fullmatch(r"cycle-\d+-[a-f0-9]+", rejection.get("cycle_id", "")):
        raise AgencyError("No matching recorded timeout rejection")
    cycle = root / "runs" / rejection["cycle_id"]
    result = cycle / "result.json"
    if not result.is_file() or sha_file(result) != rejection_hash:
        raise AgencyError("Review must identify the exact recorded rejection hash")
    saved = load_json(result)
    if saved.get("task_id") != task_id or saved.get("outcome") != "rejected" or saved.get("reason") != rejection.get("reason"):
        raise AgencyError("Rejection history differs")
    events = gov.attempt_events(root, cycle.name)
    attempts = [row for row in events if row.get("event") == "phase_finished"
                and row.get("phase", "").startswith("oversight_qa.guest_selection")]
    if not attempts or attempts[-1].get("terminal") is not False:
        raise AgencyError("No observed missing-terminal guest selection")
    reviewed_observations = None
    if observations_file or observations_hash:
        if not observations_file or not observations_hash or sha_file(observations_file) != observations_hash:
            raise AgencyError("Review must identify the exact observation contract hash")
        from native_qa.integration import diagnostic_plan, policy
        native = policy(cfg)
        requests = load_json(observations_file)
        if not isinstance(requests, list) or not native:
            raise AgencyError("Reviewed visual observations require an approved desktop provider")
        required = {rid: platform for rid, platform in native.get("guest_acceptance", {}).items()
                    if rid in task["requirement_ids"]}
        if (len(requests) != len(required) or not required
                or {r["requirement_id"]: r["check_id"] for r in requests} != {rid: "guest:" + p for rid, p in required.items()}):
            raise AgencyError("Reviewed requests do not cover the exact approved desktop requirements")
        for request in requests:
            if set(request) != {"requirement_id", "check_id", "reason", "job"} or not request["job"].get("visual_actions"):
                raise AgencyError("Reviewed recovery supports only bounded visual observations")
            diagnostic_plan(native, request, required)
        reviewed_observations = {"sha256": observations_hash, "requests_sha256": gov.digest(requests), "requests": requests}
    state.setdefault("historical_task_blocks", []).append({
        "task_id": task_id, **block, "reopened_at": now(), "reviewed_rejection_sha256": rejection_hash,
        "approved_plan_sha256": approved["sha256"], "recovery": "guest-selection-timeout",
        "retry_timeout_seconds": selection_timeout, "reviewed_observations": reviewed_observations})
    state["task_blocks"].pop(task_id)
    write_json(root / "state.json", state)


def main(argv=None):
    global STOPPED
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, default=BASE / "config" / "project.example.json")
    commands = parser.add_subparsers(dest="command", required=True)
    for name in ("run", "resume"):
        sub = commands.add_parser(name, help="Run fresh cycles in the foreground")
        sub.add_argument("--cycles", type=int, help="Stop after this many bounded cycles")
    sub = commands.add_parser("serve", help="Poll continuously until stopped")
    sub.add_argument("--poll", type=float, default=15)
    sub.add_argument("--resume", action="store_true", help="Explicitly resume after a stop")
    sub.add_argument("--cycles", type=int, help="Maximum completed cycles")
    sub = commands.add_parser("dashboard", help="Launch the local engineering dashboard and agent settings")
    sub.add_argument("--port", type=int, default=8765, help="Local HTTP port (0 selects an available port)")
    for name in ("status", "inspect", "pause", "stop", "release-check"):
        commands.add_parser(name)
    commands.add_parser("qa-request", help="Observe only an eligible outstanding QA operation")
    sub = commands.add_parser("resolve-blocker", help="Record an exact operator response to a blocked operation")
    sub.add_argument("--response-file", type=Path, required=True)
    sub = commands.add_parser("reconcile", help="Reconcile retained evidence and recorded leases")
    sub.add_argument("--acknowledge", action="store_true", required=True,
                     help="Confirm inspection of any interrupted promotion and external effects")
    args = parser.parse_args(argv)
    if getattr(args, "cycles", None) is not None and args.cycles < 1:
        parser.error("--cycles must be a positive integer")
    if args.command == "serve" and not 1 <= args.poll <= 3600:
        parser.error("--poll must be between 1 and 3600 seconds")
    if args.command == "dashboard" and not 0 <= args.port <= 65535:
        parser.error("--port must be between 0 and 65535")
    try:
        profile = load_json(args.config.resolve(strict=True))
        if profile.get("profile_version") == 2:
            from supervisor import sprint_loop, sprint_state
            root = Path(profile["state_dir"])
            if args.command == "resolve-blocker":
                response = load_json(args.response_file.resolve(strict=True))
                receipt = sprint_loop.resolve_blocker(profile, response)
                print(json.dumps({"response_ref": receipt}))
                return 0
            if args.command in ("pause", "stop"):
                signal_control(root, args.command)
                return 0
            if args.command in ("status", "inspect"):
                from supervisor.completion import project_status
                print(json.dumps(project_status(profile), indent=2))
                return 0
            if args.command == "reconcile":
                result = sprint_loop.reconcile(profile, acknowledge=args.acknowledge)
                print(json.dumps({"status": result["status"], "reconciliation_required": result["reconciliation_required"]}))
                return 0
            if args.command in ("run", "resume", "serve"):
                def on_v2_signal(signum, frame):
                    global STOPPED
                    STOPPED = True
                    signal_control(root, "stop")
                signal.signal(signal.SIGINT, on_v2_signal)
                if hasattr(signal, "SIGBREAK"):
                    signal.signal(signal.SIGBREAK, on_v2_signal)
                result = run_agency(dict(profile, _config_path=str(args.config.resolve())), root, None,
                    args.command == "resume" or getattr(args, "resume", False),
                    getattr(args, "cycles", None), args.command == "serve", getattr(args, "poll", 15))
                print(json.dumps({"status": result["status"], "cycle": result["cycle"]}))
                return 0 if result["status"] in ("completed", "delivered", "paused", "stopped", "running") else 1
            if args.command == "qa-request":
                result = sprint_loop.run(dict(profile, _config_path=str(args.config.resolve())),
                                         cycles=1, resume=True, qa_only=True)
                print(json.dumps({"status": result["status"], "cycle": result["cycle"]}))
                return 0 if result["status"] in ("running", "completed", "delivered") else 1
            if args.command == "release-check":
                from supervisor.completion import project_status
                status = project_status(profile)
                print(json.dumps({"release_ready": status["release_ready"], "reason": status["reason"]}))
                return 0 if status["release_ready"] else 1
            raise AgencyError("Command is unavailable for the v2 profile")
        raise AgencyError("Legacy profile requires its compatible pinned Supervisor v0.3.x release; use migrate-v03 inspect for reviewed conversion")
    except Exception as exc:
        print(f"Agency blocked: {exc}", file=sys.stderr, flush=True)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
