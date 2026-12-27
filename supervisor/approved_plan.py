"""Deterministic compilation and verification of operator-approved plans."""
import hashlib
from collections import defaultdict
from graphlib import CycleError, TopologicalSorter
import json
from pathlib import Path

from inventory import verify_plain_tree
from protected_assertions import parse as parse_check
import verification


CHECK_FORMAT = ("Use exactly the example imports, one unittest.TestCase class and one test method. "
                "Assign each check([literal string arguments]) result to a fresh variable, then compare "
                "its exit_code or output (optionally output.strip()) with a literal using assertEqual, "
                "assertNotEqual, assertIn, assertNotIn or ordered comparison assertions. "
                "All commands must be asserted. Do not add imports, helper functions, control flow, "
                "host operations, dynamic expressions or computed command arguments.")

STRATEGY_FORMAT = (
    "For new checks include verification with version 1, fidelity, purpose, assertion, fixture, "
    "dependencies (array of relevant dependency descriptions), and testability (minimal observation "
    "or control points). Protected checks use purpose routine and fidelity static, component, "
    "simulation or integration. Execute real application logic for behavioral checks, using controlled "
    "dependencies for simulation. Native checks use purpose affected or acceptance and fidelity "
    "user, platform or device. Acceptance user journeys run at final review and when their paths "
    "change; list the actual UI/target wiring paths precisely. Use affected for native observations "
    "needed on every affected change. Keep native_platforms for required acceptance. "
    "Example protected verification: "
    '{"version":1,"fidelity":"simulation","purpose":"routine","assertion":"Cancel clears queued work",'
    '"fixture":"Seed a queue and use a controlled clock","dependencies":["clock and audio sink"],'
    '"testability":"Expose queue state and inject clock and sink"}. '
    "Reuse valid existing project entry points and preserve previously approved checks.")


def validate_check(check):
    classname, method = check["test"].split("::")
    parse_check(check["python"], classname, method)


def validate_native_jobs(native_checks, definitions):
    """Validate each native job and index its requirement/platform obligations."""
    from native_qa import contracts as native
    names = set()
    covered = set()
    for check in native_checks:
        if "verification" in check:
            verification.validate(check["verification"], native=True)
            if (check["verification"]["fidelity"] == "user"
                    and not check.get("guest_job")
                    and not any(a.get("operation") in ("navigate", "launch", "click", "type")
                                for a in check["actions"])):
                raise ValueError("User verification requires a user workflow")
        name = native.identifier(check["id"])
        if (name in names or check["platform"] not in native.PLATFORMS or not check.get("paths")
                or not check.get("requirements")):
            raise ValueError("Invalid approved native check")
        names.add(name)
        from native_qa import guest_jobs
        if check.get("guest_job"):
            if check.get("actions"):
                raise ValueError("Choose one native test method")
            guest_jobs.plan(check["platform"], check["guest_job"])
        else:
            native.plan(check["platform"], check["actions"])
        native.diagnostic_catalog(check)
        for rid in check["requirements"]:
            if rid not in definitions:
                raise ValueError("Unknown native requirement")
            covered.add((rid, check["platform"]))
    return covered


def validate_native_configuration(plan):
    """Validate platform configuration and approved application bindings."""
    if plan.get("native_web_runtime") not in (None, "static", "isolated"):
        raise ValueError("Invalid native web runtime")
    if set(plan.get("native_builds", {})) - {"web", "windows", "linux", "android", "ios"}:
        raise ValueError("Invalid native build platform")
    if plan.get("native_apps"):
        from native_qa.enrollment import validate_app
        for platform, app in plan["native_apps"].items():
            if platform not in ("windows", "linux", "android", "ios"):
                raise ValueError("Invalid native application platform")
            validate_app(platform, app)



def validate_native_coverage(plan, req, definitions, checks):
    """Validate native jobs once and reuse their indexed platform obligations."""
    native_checks = plan.get("native_checks", [])
    covered = set()
    validate_native_configuration(plan)
    if native_checks or any(r.get("native_platforms") for r in req):
        covered = validate_native_jobs(native_checks, definitions)
        for r in req:
            platforms = r.get("native_platforms", [])
            if not isinstance(platforms, list) or any((r["id"], p) not in covered and
                    plan.get("guest_acceptance", {}).get(r["id"]) != p for p in platforms):
                raise ValueError("Required platform lacks an approved native check")

    for rid, platform in plan.get("guest_acceptance", {}).items():
        if rid not in definitions or platform not in ("linux", "windows"):
            raise ValueError("Invalid guest acceptance")
    for rid, platforms in plan.get("live_requirements", {}).items():
        if (rid not in definitions or not isinstance(platforms, list) or not platforms
                or any(p not in ("windows", "linux", "web", "android", "ios") for p in platforms)):
            raise ValueError("Invalid live requirement platform coverage")
        for platform in platforms:
            if (plan.get("guest_acceptance", {}).get(rid) != platform
                    and (rid, platform) not in covered
                    and "blocked" not in checks[rid]):
                raise ValueError("Live requirement lacks independent acceptance: " + rid)
    for rid, item in plan.get("acceptance_prerequisites", {}).items():
        if (rid not in checks or item.get("kind") not in ("provider", "external")
                or not item.get("reason") or item["reason"] != checks[rid].get("blocked")
                or (item["kind"] == "provider" and item.get("platform") != plan.get("guest_acceptance", {}).get(rid))):
            raise ValueError("Invalid acceptance prerequisite: " + rid)

def validate_task_traceability(plan, req, tasks, requirement_tasks, definitions, checks):
    """Validate the dependency graph and derived acceptance using one index."""
    dependency_map = {t["id"]: set(t.get("dependencies", [])) for t in tasks}
    if any(not deps <= dependency_map.keys() for deps in dependency_map.values()):
        raise ValueError("Unresolved dependency or cycle")
    try:
        order = tuple(TopologicalSorter(dependency_map).static_order())
    except CycleError as exc:
        raise ValueError("Unresolved dependency or cycle") from exc
    # Derived acceptance uses the same validated graph as cycle detection.
    # Compute its transitive closure once in dependency order when needed.
    ancestors = {}
    if any("derived_from" in definition for definition in req):
        for tid in order:
            direct = dependency_map[tid]
            ancestors[tid] = set(direct).union(*(ancestors[dep] for dep in direct))
    for definition in req:
        if "derived_from" not in definition:
            continue
        rid = definition["id"]
        originals = definition["derived_from"]
        if (not isinstance(originals, list) or not originals or len(set(originals)) != len(originals)
                or rid in originals or not set(originals) <= definitions.keys()
                or checks.get(rid) != {"deferred": True}
                or any("blocked" not in checks.get(original, {}) and "native" not in checks.get(original, {})
                       and original not in plan.get("guest_acceptance", {}) for original in originals)
                or any(not any(t.get("verification_only") for t in requirement_tasks[original])
                       for original in originals)):
            raise ValueError("Invalid local engineering traceability: " + rid)
        owners = {t["id"] for t in requirement_tasks[rid]}
        if any(not t.get("verification_only") or not owners <= ancestors[t["id"]]
               for original in originals for t in requirement_tasks[original]):
            raise ValueError("Original acceptance must follow its local engineering: " + rid)



def render(plan, fingerprint):
    from desktop_scope import check_plan
    if "qa_policy" in plan and (plan["qa_policy"] != "functional-v1" or plan.get("adoption", {}).get("version") != 3):
        raise ValueError("Unsupported approved QA policy")
    check_plan(plan)
    req = plan["requirements"]
    ids = [r["id"] for r in req]
    if not ids or len(set(ids)) != len(ids):
        raise ValueError("Requirements must have unique IDs")
    if any(not all(isinstance(r.get(k), str) and r[k].strip() for k in ("id", "text", "version")) for r in req):
        raise ValueError("Requirements need nonempty IDs, text and versions")
    definitions = {r["id"]: r for r in req}
    if "qa_dependencies" in plan:
        import change_qa
        declared, _ = change_qa.mappings({"change_qa": {"mode": "targeted",
                                                        "requirements": plan["qa_dependencies"]}})
        if (not set(declared) <= definitions.keys()
                or any(not set(row.get("depends_on", [])) <= definitions.keys()
                       or row.get("complete") and not row.get("paths") for row in declared.values())):
            raise ValueError("Invalid reviewed QA dependencies")
    commands = plan.get("project_commands")
    if commands is not None:
        if (not isinstance(commands, dict) or not {"test_commands", "validation_commands"} <= set(commands)
                or set(commands) - {"test_commands", "validation_commands", "command_working_directories", "toolchain_roots", "dependency_prerequisites"}
                or not commands["test_commands"] or any(not isinstance(commands[key], list)
                                                         for key in ("test_commands", "validation_commands"))
                or any(not isinstance(argv, list) or not argv or not all(isinstance(arg, str) and arg for arg in argv)
                       for key in ("test_commands", "validation_commands") for argv in commands[key])):
            raise ValueError("Invalid proposed project command configuration")
        for item in commands.get("dependency_prerequisites", []):
            if (not isinstance(item, dict) or set(item) != {"kind", "directory", "reason"}
                    or not all(isinstance(v, str) and v.strip() for v in item.values())):
                raise ValueError("Invalid project dependency prerequisite")
        from project_commands import working_directories
        working_directories(commands)
    tasks = plan["tasks"]
    tids = [t["id"] for t in tasks]
    if not tasks or len(set(tids)) != len(tids):
        raise ValueError("Tasks must have unique IDs")
    covered = set()
    requirement_tasks = defaultdict(list)
    from project_scope import canonical_scope, within
    permitted = canonical_scope(plan.get("editable_scope", ["."]))
    from onboarding_stages import EXTERNAL_CAPABILITIES
    for t in tasks:
        maintenance = t.get("maintenance")
        if maintenance is not None:
            if (not isinstance(maintenance, dict) or set(maintenance) != {"kind", "rationale"}
                    or maintenance["kind"] != "architecture"
                    or not isinstance(maintenance["rationale"], str)
                    or len(maintenance["rationale"].strip()) < 12
                    or t.get("verification_only")):
                raise ValueError("Invalid architectural maintenance assignment: " + t["id"])
        capabilities = t.get("required_capabilities", [])
        if (not isinstance(capabilities, list) or any(cap not in EXTERNAL_CAPABILITIES for cap in capabilities)
                or len(set(capabilities)) != len(capabilities) or capabilities and not t.get("prerequisite")):
            raise ValueError("Invalid external capability prerequisite")
        refs = t["requirement_ids"]
        if not refs or len(set(refs)) != len(refs) or not set(refs) <= definitions.keys():
            raise ValueError("Invalid requirement references")
        if t["criteria"] != [definitions[r]["text"] for r in refs]:
            raise ValueError("Criteria must match requirement text")
        covered.update(refs)
        for rid in refs:
            requirement_tasks[rid].append(t)
        # Canonical scope validation rejects unsafe paths and checks authority.
        if not within(canonical_scope(t["scope"]), permitted):
            raise ValueError("Task exceeds the approved editable scope: " + t["id"])
        if not t["scope"] or not t.get("evidence") or not t.get("summary", "").strip():
            raise ValueError("Summary, scope and evidence required")
        if t.get("queue", "integration") not in ("integration", "break-fix") or type(t.get("priority", 0)) is not int:
            raise ValueError("Invalid queue or priority")
    milestones = plan.get("qa_milestones", {})
    if not isinstance(milestones, dict):
        raise ValueError("Invalid approved QA milestones")
    by_task = {task["id"]: task for task in tasks}
    for tid, refs in milestones.items():
        if (tid not in by_task or not isinstance(refs, list) or not refs
                or len(set(refs)) != len(refs) or not set(refs) <= set(by_task[tid]["requirement_ids"])):
            raise ValueError("Invalid approved QA milestone: " + tid)
    if covered != set(ids):
        raise ValueError("Orphan requirements: " + ", ".join(sorted(set(ids) - covered)))
    checks = plan["checks"]
    validate_task_traceability(plan, req, tasks, requirement_tasks, definitions, checks)
    native_references = {(check.get("id"), rid)
                         for check in plan.get("native_checks", [])
                         if isinstance(check.get("id"), str)
                         for rid in check.get("requirements", []) if isinstance(rid, str)}
    if set(checks) != set(ids):
        raise ValueError("Each requirement needs a protected test")
    for rid, check in checks.items():
        if check == {"deferred": True} and plan.get("adoption", {}).get("version") == 3:
            continue
        if "native" in check:
            if ("python" not in check and set(check) != {"native"}) or not isinstance(check["native"], str) or (check["native"], rid) not in native_references:
                raise ValueError("Missing native acceptance: " + rid)
            if "python" not in check:
                continue
        if "blocked" in check:
            if set(check) != {"blocked"} or not isinstance(check["blocked"], str) or not check["blocked"].strip():
                raise ValueError("Invalid acceptance prerequisite: " + rid)
            if plan.get("adoption", {}).get("version") == 3:
                continue
            owners = requirement_tasks[rid]
            if len(owners) != 1 or owners[0].get("prerequisite") != check["blocked"]:
                raise ValueError("Blocked acceptance needs a matching task prerequisite: " + rid)
            continue
        if "verification" in check:
            verification.validate(check["verification"])
        parts = check["test"].split("::")
        if len(parts) != 2 or not all(part.isidentifier() for part in parts) or not parts[1].startswith("test"):
            raise ValueError("Check identity must be ClassName::test_method")
        validate_check(check)
    validate_native_coverage(plan, req, definitions, checks)

    def encoded(obj):
        return json.dumps(obj, indent=2, ensure_ascii=False) + "\n"
    files = {}
    rules = []
    for i, rid in enumerate(ids):
        check = checks[rid]
        if "blocked" in check or "deferred" in check or ("native" in check and "python" not in check):
            continue
        name = f"test_requirement_{i}.py"
        files["suite/" + name] = check["python"]
        rules.append({"argv": ["python.exe", "-B", "-m", "unittest", "discover", "-s", "{suite}", "-p", name, "-v"],
            "pattern": r"Ran (\d+) tests?", "minimum": 1, "runner": "blackbox-unittest",
            "expected_tests": [name + "::" + check["test"]], "requirement_ids": [rid],
            **({"verification": check["verification"]} if "verification" in check else {})})
    if not rules:
        files["suite/.keep"] = "Acceptance is provided by approved native checks or recorded prerequisites.\n"
    files.update({"checks.json": encoded(rules), "requirements.json": encoded({"requirements": req}),
                  "tasks.json": encoded(tasks), "brief.md": plan["brief"] + "\n",
                  "design.md": plan["design"] + "\n", "roadmap.md": plan["roadmap"] + "\n",
                  "approval.json": encoded({"plan_sha256": fingerprint})})
    inventory = {name: hashlib.sha256(text.encode("utf-8")).hexdigest() for name, text in files.items()}
    files["inventory.json"] = encoded(inventory)
    return files


def verify(plan_path, fingerprint, root):
    plan_path, root = Path(plan_path), Path(root)
    raw = plan_path.read_bytes()
    if hashlib.sha256(raw).hexdigest() != fingerprint:
        raise ValueError("Plan changed after approval")
    expected = render(json.loads(raw.decode("utf-8-sig")), fingerprint)
    verify_plain_tree(root)
    actual = {}
    for path in root.rglob("*"):
        if path.is_file():
            if path.stat().st_nlink != 1:
                raise ValueError("Linked compiled artifact: " + str(path))
            actual[path.relative_to(root).as_posix()] = path.read_bytes()
    if actual != {name: value.encode("utf-8") for name, value in expected.items()}:
        raise ValueError("Compiled inventory differs from the approved plan")
    return expected


def verify_profile(config):
    """Check the approved artifacts and the actual runner inputs together."""
    binding = config.get("approved_plan")
    if not binding:
        return
    delegation = binding.get("delegation")
    if delegation:
        path = Path(delegation["path"])
        raw = path.read_bytes()
        if hashlib.sha256(raw).hexdigest() != delegation["sha256"]:
            raise ValueError("Delegated approval record changed")
        record = json.loads(raw.decode("utf-8-sig"))
        if (record.get("mode") != "delegated" or record.get("plan_sha256") != binding["sha256"]
                or Path(record["source"]).resolve() != Path(config["source_root"]).resolve()
                or record.get("source_excludes", []) != config.get("source_excludes", [])
                or record.get("review", {}).get("accepted") is not True):
            raise ValueError("Delegated approval differs from the bound profile")
    expected = verify(binding["path"], binding["sha256"], Path(binding["compiled"]))
    root = Path(binding["compiled"]).resolve(strict=True)
    if (Path(config["tasks_file"]).resolve() != root / "tasks.json" or
            Path(config.get("requirements_file", "")).resolve() != root / "requirements.json"):
        raise ValueError("Profile task or requirement path differs from approved plan")
    suite = config["protected_suite"]
    suite_root = Path(suite["root"])
    verify_plain_tree(suite_root)
    actual = {}
    for path in suite_root.rglob("*"):
        if path.is_file():
            if path.stat().st_nlink != 1:
                raise ValueError("Linked protected artifact")
            actual["suite/" + path.relative_to(suite_root).as_posix()] = path.read_bytes()
    wanted = {name: value.encode("utf-8") for name, value in expected.items() if name.startswith("suite/")}
    if actual != wanted or suite["checks"] != json.loads(expected["checks.json"]):
        raise ValueError("Profile protected suite differs from approved plan")
    plan = json.loads(Path(binding["path"]).read_text(encoding="utf-8-sig"))
    if config.get("native_qa") and (config["native_qa"].get("desktop_scope") != plan.get("desktop_scope")):
        raise ValueError("Native provider scope differs from the approved plan")
    if plan.get("adoption", {}).get("version") == 3 and (
            config.get("objective", plan["brief"]) != plan["brief"]
            or delegation and record.get("authority") != plan["brief"]):
        raise ValueError("Profile objective or delegated authority differs from the approved milestone")
    if plan.get("project_commands") and any(config.get(group, []) != argv
            for group, argv in plan["project_commands"].items() if group != "dependency_prerequisites"):
        raise ValueError("Project commands differ from the approved plan")
    if plan.get("native_checks") and (config.get("native_qa") or {}).get("checks") != plan["native_checks"]:
        raise ValueError("Profile native checks differ from approved plan")
    for rid, platform in (config.get("native_qa") or {}).get("guest_acceptance", {}).items():
        if (plan.get("adoption", {}).get("version") == 3 or "guest_acceptance" in plan) and plan.get("guest_acceptance", {}).get(rid) != platform:
            raise ValueError("Profile guest acceptance differs from approved plan: " + rid)
    for rid, platform in plan.get("guest_acceptance", {}).items():
        if "blocked" in plan["checks"][rid]:
            continue
        native = config.get("native_qa") or {}
        if native.get("guest_acceptance", {}).get(rid) != platform or platform not in native.get("builds", {}):
            raise ValueError("Profile lacks approved guest acceptance: " + rid)

def validate_remaining_split(previous, incoming, task_id):
    """Authorize only a structural split of one unfinished task contract."""
    if {k: v for k, v in previous.items() if k != "tasks"} != {
            k: v for k, v in incoming.items() if k != "tasks"}:
        raise ValueError("A remaining split cannot change milestone or checks")
    old = {t["id"]: t for t in previous["tasks"]}
    new = {t["id"]: t for t in incoming["tasks"]}
    if task_id not in old or task_id in new:
        raise ValueError("Split must replace the original task")
    parent = old[task_id]
    children = [t for tid, t in new.items() if tid not in old]
    if len(children) < 2 or set(old) - set(new) != {task_id}:
        raise ValueError("Split must introduce at least two tasks")
    if set().union(*(set(t["requirement_ids"]) for t in children)) != set(parent["requirement_ids"]):
        raise ValueError("Split must retain exactly the original requirements")
    for child in children:
        if child.get("scope") != parent.get("scope"):
            raise ValueError("Split must preserve authorized scope")
        if set(child.get("dependencies", [])) - set(parent.get("dependencies", [])) - {
                t["id"] for t in children}:
            raise ValueError("Split introduces unrelated dependencies")
        if not set(parent.get("dependencies", [])) <= set(child.get("dependencies", [])):
            raise ValueError("Split must retain prerequisites")
        if child.get("verification_only", False) != parent.get("verification_only", False):
            raise ValueError("Split cannot change task role")
    child_ids = {t["id"] for t in children}
    for tid in set(old) - {task_id}:
        expected = dict(old[tid])
        deps = expected.get("dependencies", [])
        if task_id in deps:
            expected["dependencies"] = sorted((set(deps) - {task_id}) | child_ids)
        actual = dict(new[tid])
        if "dependencies" in actual:
            actual["dependencies"] = sorted(actual["dependencies"])
        if "dependencies" in expected:
            expected["dependencies"] = sorted(expected["dependencies"])
        if actual != expected:
            raise ValueError("Split changes unrelated task: " + tid)
    return children


def compatible_implementation_gate(cfg, old_gate, current_gate):
    """Accept only unchanged controls across committed, validated task splits."""
    if not isinstance(old_gate, str) or len(old_gate) != 64 or any(c not in "0123456789abcdef" for c in old_gate):
        return False
    if old_gate == current_gate:
        return True
    import routed
    root = Path(cfg["state_dir"]) / "plan-migrations"
    if not root.is_dir():
        return False
    edges = {}
    for directory in root.iterdir():
        if not (directory / "committed.json").is_file():
            continue
        try:
            before = json.loads((directory / "before.json").read_text(encoding="utf-8"))
            after = json.loads((directory / "after.json").read_text(encoding="utf-8"))
            allowed = {"tasks_file", "requirements_file", "approved_plan", "protected_suite"}
            if any(before.get(k) != after.get(k) for k in before.keys() | after.keys() if k not in allowed):
                continue
            a, b = before["approved_plan"], after["approved_plan"]
            committed = json.loads((directory / "committed.json").read_text(encoding="utf-8"))
            if committed.get("plan_sha256") != b["sha256"]:
                continue
            old_raw, new_raw = Path(a["path"]).read_bytes(), Path(b["path"]).read_bytes()
            if hashlib.sha256(old_raw).hexdigest() != a["sha256"] or hashlib.sha256(new_raw).hexdigest() != b["sha256"]:
                continue
            old, new = json.loads(old_raw.decode("utf-8-sig")), json.loads(new_raw.decode("utf-8-sig"))
            if before["protected_suite"]["checks"] != after["protected_suite"]["checks"]:
                continue
            removed = {t["id"] for t in old["tasks"]} - {t["id"] for t in new["tasks"]}
            if len(removed) != 1:
                continue
            validate_remaining_split(old, new, removed.pop())
            first, second = routed.gate_identity(before), routed.gate_identity(after)
            edges.setdefault(first, set()).add(second)
        except (OSError, ValueError, KeyError, TypeError):
            continue
    visited, todo = set(), [old_gate]
    while todo:
        gate = todo.pop()
        if gate == current_gate:
            return True
        if gate not in visited:
            visited.add(gate)
            todo.extend(edges.get(gate, ()))
    return False
