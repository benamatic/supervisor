"""Prepare an operator-owned project profile and pin a separately provisioned runtime."""
import argparse
import hashlib
import json
from pathlib import Path
import shutil
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "supervisor"))
from inventory import sha, verify_plain_tree


def command_array(value):
    command = json.loads(value)
    if not isinstance(command, list) or not command or not all(isinstance(x, str) and x for x in command):
        raise argparse.ArgumentTypeError("Expected a nonempty JSON array of strings")
    return command


def migrate_profile(args):
    """Create a sibling profile without changing the old profile or state."""
    import agency
    import project_runner
    from inventory import verify_inventory
    old = args.profile.resolve(strict=True)
    new = args.output.resolve()
    if new.parent != old.parent or new.exists():
        raise ValueError("Use a new sibling profile to retain existing relative paths")
    config = json.loads(old.read_text(encoding="utf-8-sig"))
    if config.get("mode") != "project":
        raise ValueError("Only existing project profiles need this migration")
    source = (old.parent / config["source_root"]).resolve(strict=True)
    state = (old.parent / config["state_dir"]).resolve()
    suite = args.protected_suite.resolve(strict=True)
    manifest = new.with_suffix(".suite-manifest.json")
    if any(path.is_relative_to(boundary) or boundary.is_relative_to(path)
           for path in (new, manifest, suite) for boundary in (source, state / "runs")):
        raise ValueError("Keep the migration profile, suite and manifest outside worker-writable paths")
    checks = json.loads(args.protected_checks.read_text(encoding="utf-8-sig"))
    if not checks or any(not check.get("expected_tests") for check in checks):
        raise ValueError("Provide explicit expected_tests for each protected check")
    verify_plain_tree(suite)
    files = {path.relative_to(suite).as_posix(): sha(path) for path in suite.rglob("*") if path.is_file()}
    if not files:
        raise ValueError("Protected suite is empty")
    with manifest.open("x", encoding="utf-8") as stream:
        json.dump(files, stream, indent=2)
    created = False
    try:
        config.update(workflow="routed", protected_suite={"root": str(suite), "manifest": str(manifest),
                      "sha256": sha(manifest), "checks": checks})
        with new.open("x", encoding="utf-8") as stream:
            created = True
            json.dump(config, stream, indent=2)
        project_runner.runtime(agency.config_from(new))
        verify_inventory(suite, manifest, sha(manifest))
    except BaseException:
        if created:
            new.unlink()
        manifest.unlink()
        raise
    print(new)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="kind", required=True)
    for kind in ("demo", "project"):
        p = sub.add_parser(kind, help=("Prepare a disposable calculator demonstration" if kind == "demo" else
            "Prepare an already authored project contract; use onboard.py for project discovery and adoption"),
            description=(None if kind == "demo" else
                "Prepare an existing task contract and protected suite. This command does not discover or "
                "plan a project. Use tools/onboard.py --mode adopt for a complete existing-project roadmap."))
        p.add_argument("--workspace", required=True, type=Path, help="New operator-owned directory")
        p.add_argument("--runtime", required=True, type=Path, help="Provisioned standalone toolchain directory")
        p.add_argument("--codex", default="codex", help="Authorized Codex CLI executable")
        p.add_argument("--codex-read-root", action="append", default=[], type=Path,
                       help="Additional directory the Codex sandbox may read")
        if kind == "project":
            p.add_argument("--source", required=True, type=Path)
            p.add_argument("--source-exclude", action="append", default=[],
                           help=argparse.SUPPRESS)
            p.add_argument("--tasks", required=True, type=Path, help="Complete operator-authored executable task contract")
            p.add_argument("--objective", required=True, help="Objective covered by the supplied contract")
            p.add_argument("--commands-file", type=Path, help="JSON with test_commands and validation_commands")
            p.add_argument("--protected-suite", required=True, type=Path, help="Operator-owned test directory")
            p.add_argument("--protected-checks", required=True, type=Path, help="JSON array of argv, pattern and minimum rules")
            p.add_argument("--approved-plan", type=Path, help="Reviewed onboarding plan")
            p.add_argument("--plan-sha256", help="Approved plan SHA256")
            p.add_argument("--delegation-record", type=Path, help="Recorded delegated plan approval")
            p.add_argument("--test-command", action="append", type=command_array, default=[])
            p.add_argument("--validation-command", action="append", type=command_array, default=[])
    p = sub.add_parser("migrate-profile", help="Pin a protected suite for an existing project profile")
    p.add_argument("--profile", required=True, type=Path)
    p.add_argument("--output", required=True, type=Path)
    p.add_argument("--protected-suite", required=True, type=Path)
    p.add_argument("--protected-checks", required=True, type=Path)
    args = parser.parse_args()
    if args.kind == "migrate-profile":
        migrate_profile(args)
        return
    workspace = args.workspace.resolve()
    runtime = args.runtime.resolve(strict=True)
    verify_plain_tree(runtime)
    if not runtime.is_dir() or workspace.exists() or workspace.is_relative_to(runtime):
        parser.error("Use a new workspace outside the runtime")
    codex = shutil.which(args.codex)
    if not codex:
        parser.error("Codex CLI was not found")
    roots = [p.resolve(strict=True) for p in args.codex_read_root]
    git = shutil.which("git")
    if not git:
        parser.error("Git was not found")
    git_path = Path(git).resolve()
    # Git for Windows places its command shim in <installation>/cmd.
    roots.append(git_path.parent.parent if git_path.parent.name.lower() == "cmd" else git_path.parent)
    if args.kind == "project":
        if not args.approved_plan:
            print("Preparing a manual task contract. Scope is limited to the supplied tasks and checks. "
                  "For full project planning and adoption, use tools/onboard.py --mode adopt.", file=sys.stderr)
        source, tasks = args.source.resolve(strict=True), args.tasks.resolve(strict=True)
        if not source.is_dir() or not tasks.is_file() or tasks.is_relative_to(source) or workspace.is_relative_to(source):
            parser.error("Keep the workspace and task contracts outside the source")
        import adapter
        source_excludes = list(dict.fromkeys([*args.source_exclude, *adapter.checkout_excludes(source, ROOT)]))
        adapter.validate_source_excludes(source, source_excludes)
        objective, tests, validation = args.objective, args.test_command, args.validation_command
        if args.commands_file:
            commands = json.loads(args.commands_file.read_text(encoding="utf-8-sig"))
            for key, destination in (("test_commands", tests), ("validation_commands", validation)):
                rows = commands.get(key, [])
                if not isinstance(rows, list):
                    parser.error(key + " must be an array of argument arrays")
                for row in rows:
                    destination.append(command_array(json.dumps(row)))
        if not tests:
            parser.error("Configure at least one independent test command")
    else:
        source, tasks = workspace / "source", workspace / "tasks.json"
        objective = "Correct the calculator regression"
        tests = [["python.exe", "-B", "-m", "unittest", "discover", "-s", ".", "-p", "test_calc.py", "-v"]]
        validation = []
    if args.kind == "project":
        suite_source = args.protected_suite.resolve(strict=True)
        verify_plain_tree(suite_source)
        suite_checks = json.loads(args.protected_checks.read_text(encoding="utf-8-sig"))
        native_only = (args.approved_plan and
                       json.loads(args.approved_plan.read_text(encoding="utf-8-sig")).get("native_checks"))
        deferred = (args.approved_plan and json.loads(args.approved_plan.read_text(
            encoding="utf-8-sig")).get("adoption", {}).get("version") == 3)
        if (not suite_checks and not native_only and not deferred) or any(not check.get("expected_tests") or check.get("runner", "blackbox-unittest") != "blackbox-unittest"
                                   for check in suite_checks):
            parser.error("Protected checks require expected_tests and the blackbox-unittest runner")
    else:
        suite_source = None
        suite_checks = [{"argv": ["python.exe", "-B", "-m", "unittest", "discover", "-s", "{suite}", "-v"],
                         "pattern": r"Ran (\d+) tests?", "minimum": 1,
                         "expected_tests": ["test_calc.py::Addition::test_add"], "runner": "blackbox-unittest"}]
    workspace.mkdir(parents=True)
    if args.kind == "demo":
        source.mkdir()
        example = ROOT / "examples" / "calculator"
        for name in ("calc.py", "test_calc.py"):
            shutil.copyfile(example / "source" / name, source / name)
        shutil.copyfile(example / "tasks.json", tasks)
    suite = workspace / "protected-suite"
    if suite_source:
        shutil.copytree(suite_source, suite)
    else:
        suite.mkdir()
        (suite / "test_calc.py").write_text(
            "import unittest\nfrom supervisor_blackbox import check\n\n"
            "class Addition(unittest.TestCase):\n"
            "    def test_add(self):\n"
            "        result = check(['python.exe', '-B', '-c', 'from calc import add; print(add(7, 3))'])\n"
            "        self.assertEqual(result.exit_code, 0)\n"
            "        self.assertEqual(result.output.strip(), '10')\n", encoding="utf-8")
    suite_manifest = workspace / "suite-manifest.json"
    suite_manifest.write_text(json.dumps({p.relative_to(suite).as_posix(): sha(p)
        for p in sorted(suite.rglob("*")) if p.is_file()}, indent=2) + "\n", encoding="utf-8")
    manifest = {p.relative_to(runtime).as_posix(): sha(p) for p in sorted(runtime.rglob("*")) if p.is_file()}
    if not manifest:
        parser.error("Runtime inventory is empty")
    inventory = workspace / "runtime-manifest.json"
    inventory.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    config = {
        "mode": "project", "enabled": True, "objective": objective,
        "source_root": str(source), "state_dir": str(workspace / "state"), "tasks_file": str(tasks),
        "codex": [str(Path(codex).resolve())], "protected_codex_permissions": True,
        "codex_read_roots": list(dict.fromkeys(map(str, roots))), "toolchain_root": str(runtime.parent),
        "execution_worker": {"root": str(runtime), "manifest": str(inventory),
            "manifest_sha256": hashlib.sha256(inventory.read_bytes()).hexdigest()},
        "validation_commands": validation, "test_commands": tests,
        "observe_unittest_baseline": bool(getattr(args, "commands_file", None) and commands.get("observe_unittest_baseline") is True),
        "protected_suite": {"root": str(suite), "manifest": str(suite_manifest),
            "sha256": sha(suite_manifest), "checks": suite_checks},
        "policy_evolution": {"enabled": False, "allow_live_activation": False},
    }
    if args.kind == "project" and source_excludes:
        config["source_excludes"] = source_excludes
    if args.kind == "project" and args.approved_plan:
        plan = json.loads(args.approved_plan.read_text(encoding="utf-8-sig"))
        # A deferred planning prerequisite does not erase the approved live
        # obligation. Only a verified candidate-bound observation resolves it.
        live = {rid: platform for rid, platform in plan.get("guest_acceptance", {}).items()
                if "blocked" not in plan["checks"][rid] or
                platform in (commands.get("native_qa") or {}).get("builds", {})}
        if live:
            native = commands.get("native_qa") or {}
            native.setdefault("guest_acceptance", {}).update(live)
            # The approved profile must retain every live obligation.
            if not native.get("install_root") or any(p not in native.get("builds", {}) for p in live.values()):
                raise ValueError("Live acceptance requires a configured native installation and desktop build")
            native.setdefault("checks", [])
            config["native_qa"] = native
    if getattr(args, "commands_file", None) and commands.get("native_qa"):
        native = config.setdefault("native_qa", {})
        live = native.get("guest_acceptance", {}).copy()
        config["native_qa"] = commands["native_qa"]
        native = config["native_qa"]
        native.setdefault("guest_acceptance", {}).update(live)
        for key in ("install_root",):
            if native.get(key):
                native[key] = str((args.commands_file.parent / native[key]).resolve())
        for node in native.get("nodes", {}).values():
            for key in ("ca", "cert", "key"):
                node[key] = str((args.commands_file.parent / node[key]).resolve())
    if getattr(args, "commands_file", None) and "change_qa" in commands:
        config["change_qa"] = commands["change_qa"]
    elif config.get("native_qa") and args.kind == "project" and args.approved_plan:
        import change_qa
        plan = json.loads(args.approved_plan.read_text(encoding="utf-8-sig"))
        config["change_qa"] = change_qa.initial_policy(plan)
    if args.kind == "project" and (args.approved_plan or args.plan_sha256 or args.delegation_record):
        import approved_plan
        if not args.approved_plan or not args.plan_sha256:
            parser.error("An approved plan requires its path and SHA256")
        binding = {"path": str(args.approved_plan.resolve(strict=True)), "sha256": args.plan_sha256,
                   "compiled": str(tasks.parent)}
        if args.delegation_record:
            delegation = args.delegation_record.resolve(strict=True)
            binding["delegation"] = {"path": str(delegation), "sha256": sha(delegation)}
        config.update(approved_plan=binding, requirements_file=str(tasks.parent / "requirements.json"))
        approved_plan.verify_profile(config)
    profile = workspace / "project.json"
    temporary = profile.with_suffix(".json.tmp")
    temporary.write_text(json.dumps(config, indent=2) + "\n", encoding="utf-8")
    temporary.replace(profile)
    print(profile)


if __name__ == "__main__":
    main()
