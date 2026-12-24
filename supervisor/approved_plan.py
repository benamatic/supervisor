"""Deterministic compilation and verification of operator-approved plans."""
import hashlib
import json
from pathlib import Path, PurePosixPath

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


def render(plan, fingerprint):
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
    tasks = plan["tasks"]
    tids = [t["id"] for t in tasks]
    if not tasks or len(set(tids)) != len(tids):
        raise ValueError("Tasks must have unique IDs")
    covered = set()
    for t in tasks:
        refs = t["requirement_ids"]
        if not refs or len(set(refs)) != len(refs) or not set(refs) <= definitions.keys():
            raise ValueError("Invalid requirement references")
        if t["criteria"] != [definitions[r]["text"] for r in refs]:
            raise ValueError("Criteria must match requirement text")
        covered.update(refs)
        for name in t["scope"]:
            p = PurePosixPath(name)
            if not name or p.is_absolute() or ".." in p.parts or "\\" in name or ":" in name or ".git" in p.parts:
                raise ValueError("Unsafe scope")
        if not t["scope"] or not t.get("evidence") or not t.get("summary", "").strip():
            raise ValueError("Summary, scope and evidence required")
        if t.get("queue", "integration") not in ("integration", "break-fix") or type(t.get("priority", 0)) is not int:
            raise ValueError("Invalid queue or priority")
    if covered != set(ids):
        raise ValueError("Orphan requirements")
    remaining = {t["id"]: set(t.get("dependencies", [])) for t in tasks}
    while remaining:
        ready = {k for k, v in remaining.items() if not v}
        if not ready:
            raise ValueError("Unresolved dependency or cycle")
        remaining = {k: v - ready for k, v in remaining.items() if k not in ready}
    checks = plan["checks"]
    if set(checks) != set(ids):
        raise ValueError("Each requirement needs a protected test")
    for rid, check in checks.items():
        if check == {"deferred": True} and plan.get("adoption", {}).get("version") == 3:
            continue
        if "native" in check:
            if ("python" not in check and set(check) != {"native"}) or not any(c.get("id") == check["native"] and rid in c.get("requirements", [])
                                                   for c in plan.get("native_checks", [])):
                raise ValueError("Missing native acceptance: " + rid)
            if "python" not in check:
                continue
        if "blocked" in check:
            if set(check) != {"blocked"} or not isinstance(check["blocked"], str) or not check["blocked"].strip():
                raise ValueError("Invalid acceptance prerequisite: " + rid)
            if plan.get("adoption", {}).get("version") == 3:
                continue
            owners = [t for t in tasks if rid in t["requirement_ids"]]
            if len(owners) != 1 or owners[0].get("prerequisite") != check["blocked"]:
                raise ValueError("Blocked acceptance needs a matching task prerequisite: " + rid)
            continue
        if "verification" in check:
            verification.validate(check["verification"])
        parts = check["test"].split("::")
        if len(parts) != 2 or not all(part.isidentifier() for part in parts) or not parts[1].startswith("test"):
            raise ValueError("Check identity must be ClassName::test_method")
        validate_check(check)
    native_checks = plan.get("native_checks", [])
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
    if native_checks or any(r.get("native_platforms") for r in req):
        from native_qa import contracts as native
        covered = set()
        names = set()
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
        for r in req:
            platforms = r.get("native_platforms", [])
            if not isinstance(platforms, list) or any((r["id"], p) not in covered and
                    plan.get("guest_acceptance", {}).get(r["id"]) != p for p in platforms):
                raise ValueError("Required platform lacks an approved native check")

    for rid, platform in plan.get("guest_acceptance", {}).items():
        if rid not in definitions or platform not in ("linux", "windows"):
            raise ValueError("Invalid guest acceptance")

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
    if plan.get("native_checks") and (config.get("native_qa") or {}).get("checks") != plan["native_checks"]:
        raise ValueError("Profile native checks differ from approved plan")
    for rid, platform in plan.get("guest_acceptance", {}).items():
        if "blocked" in plan["checks"][rid]:
            continue
        native = config.get("native_qa") or {}
        if native.get("guest_acceptance", {}).get(rid) != platform or platform not in native.get("builds", {}):
            raise ValueError("Profile lacks approved guest acceptance: " + rid)
