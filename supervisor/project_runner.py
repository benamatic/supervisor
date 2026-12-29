"""Run one supervisor-selected project check in an isolated disposable copy."""
import argparse
import sys
import json
import os
from pathlib import Path
import shutil
import re
import time
from types import SimpleNamespace

# The worker is launched with -I; only this operator-installed module directory is added.
sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(1, str(Path(__file__).resolve().parent.parent))

import governance as gov
import isolated_worker
import project_scratch
import check_artifacts
import protected_blackbox
import approved_plan
from inventory import sha, verify_inventory as _verify_inventory, verify_plain_tree, relative_file, matches_file

# This cache exists only inside a bounded trusted host batch. Every pinned
# inventory is fully reverified at the end, including when a check fails.
_batch_inventories = None


def verify_inventory(root, manifest, expected):
    key = (str(root), str(manifest), expected)
    if _batch_inventories is None:
        return _verify_inventory(root, manifest, expected)
    if key not in _batch_inventories:
        _batch_inventories[key] = _verify_inventory(root, manifest, expected)
    return _batch_inventories[key]


def runtime(config):
    spec = config.get("execution_worker") or {}
    root = Path(spec.get("root", "")).resolve(strict=True)
    allowed = Path(config.get("toolchain_root", Path(config["state_dir"]) / "toolchains")).resolve()
    if not spec.get("root") or not root.is_relative_to(allowed):
        raise ValueError("Provision a pinned runtime under the configured toolchain root")
    verify_inventory(root, spec["manifest"], spec["manifest_sha256"])
    for tool in spec.get("toolchains", []):
        verify_inventory(Path(tool["root"]), tool["manifest"], tool["manifest_sha256"])
    return root


def verified_read_roots(config, *, include_suite=True, verifier=None):
    """The suite and extra pinned resources granted read-only to QA workers."""
    specs = [(item, "path") for item in (config.get("project_qa") or {}).get("read_roots", [])]
    suite = config.get("protected_suite")
    if include_suite and suite:
        specs.insert(0, (suite, "root"))
    verify = verifier or verify_inventory
    return [verify(item[key], item["manifest"], item["sha256"]) for item, key in specs]


def _resolve_aliases(alias, roots, system):
    return {
        candidate.resolve(strict=True)
        for candidate in [
            *(p / alias for p in roots),
            *[tool for tool in system if tool.name.casefold() == alias.name.casefold()],
        ]
        if candidate.is_file()
        and (candidate in system or any(candidate.resolve(strict=True).is_relative_to(p) for p in roots))
    }


def executable(root, name, additional=(), system=()):
    path = Path(name)
    for tool in system:
        if (path.is_absolute() and path == tool) or (not path.is_absolute() and str(path).casefold() == tool.name.casefold()):
            return tool
    roots = [root.resolve(), *(Path(p).resolve() for p in additional)]
    candidates = [path] if path.is_absolute() else [p / path for p in roots]
    if os.name == "nt" and not path.is_absolute() and len(path.parts) == 1 and not path.suffix:
        # Resolve only a unique executable already inside a pinned root or
        # explicitly pinned host tools. Never consult PATH or PATHEXT.
        alias = path.with_suffix(".exe")
        if alias.name.casefold() in {"cmd.exe", "powershell.exe", "pwsh.exe", "bash.exe", "sh.exe"}:
            raise ValueError("Command shells are not executable aliases: " + name)
        resolved_aliases = _resolve_aliases(alias, roots, system)
        if len(resolved_aliases) > 1:
            raise ValueError("Ambiguous pinned executable alias: " + name)
        if resolved_aliases:
            return resolved_aliases.pop()
    for candidate in candidates:
        if candidate.is_file():
            resolved = candidate.resolve(strict=True)
            if any(resolved.is_relative_to(p) for p in roots):
                return resolved
    raise ValueError("Project checks must use an executable in a pinned runtime or toolchain: " + name)


def system_tools(config):
    """Operator-selected host executables; never change their host ACLs."""
    found, names = [], set()
    for item in (config.get("project_qa") or {}).get("system_tools", []):
        path = Path(item["path"])
        if not path.is_absolute() or path.resolve() != path:
            raise ValueError("System tool must have a canonical absolute path: " + str(path))
        args = item.get("probe_args", ["--version"])
        if not gov.string_list(args) or any("\0" in arg for arg in args):
            raise ValueError("Invalid system tool probe arguments: " + str(path))
        name = path.name.casefold()
        if name in names or not path.is_file() or sha(path) != item["sha256"]:
            raise ValueError("Missing, changed or duplicate pinned system tool: " + str(path))
        names.add(name)
        found.append(path)
    return found


def check_configuration(config, *, reconciliation_runner_hashes=None):
    gov.operation_seconds(config, "test")  # Validate all approved operation budgets.
    base = gov.digest({"settings": {key: config.get(key) for key in ("execution_worker", "protected_suite",
                      "profile_version", "contract", "approval", "project_qa", "npm_dependencies", "locked_dependencies", "validation_commands", "test_commands", "command_working_directories", "toolchain_root", "check_artifacts", "approved_plan", "observe_unittest_baseline", "operation_budgets")},
                      "unittest_driver": gov.digest(UNITTEST_DRIVER),
                      "trusted_runner": {name: ((reconciliation_runner_hashes or {}).get(name)
                                                  or sha(Path(__file__).with_name(name))) for name in
                                         ("project_runner.py", "inventory.py", "governance.py", "pytest_case_probe.py", "project_scratch.py", "execution_readiness.py", "protected_blackbox.py", "protected_assertions.py", "protected_rebind.py", "isolated_worker.py", "runner.py", "check_artifacts.py", "unittest_observation.py", "local_observation.py", "failure_reproduction.py", "failure_probe.py", "execution_reuse.py", "project_commands.py", "project_scope.py")}})
    if config.get("profile_version") == 2:
        # V2 evidence depends on the independent selection contract and
        # measured receipt/admission implementation as well as worker code.
        directory = Path(__file__).resolve().parent
        qa_files = ("desktop_readings.py", "schemas/qa_readout.json", "schemas/qa_live.json", "qa_python.py", "final_qa.py", "qa_batch.py", "schemas/qa_batch.json", "functional_qa.py", "observation_evidence.py", "project_contract.py",
                    "department_prompts.py", "templates/qa_walk.txt", "templates/qa_interaction.txt",
                    "templates/qa_behavior_review.txt", "templates/qa_gap_review.txt",
                    "desktop_tools.py", "assisted_qa.py", "templates/qa_assisted.txt", "schemas/qa_assisted.json",
                    "schemas/qa_interaction.json", "schemas/qa_walk.json", "templates/functional_qa.txt", "schemas/assignment_binding.json",
                    "schemas/functional_qa_assignment.json", "schemas/functional_qa_result.json",
                    "schemas/qa_observation_request.json", "schemas/qa_observation.json")
        qa_identity = {name: ((reconciliation_runner_hashes or {}).get(name)
                              or sha(directory / name)) for name in qa_files}
        from supervisor import department_prompts
        custom = department_prompts.overrides(department_prompts.location(config))
        qa_identity["prompt_overrides"] = gov.digest({k: v for k, v in custom.items() if k.startswith("qa_")})
        if config.get("native_qa"):
            from native_qa.integration import gate_identity
            qa_identity["native_qa"] = gate_identity(config["native_qa"])
        base = gov.digest([base, qa_identity])
    if config.get("change_qa"):
        import change_qa
        inputs = {key: sha(Path(config[key])) for key in ("tasks_file", "requirements_file") if config.get(key)}
        return gov.digest([base, config["change_qa"], change_qa.mappings(config), sha(Path(change_qa.__file__)), inputs])
    return base


def _verify_contract(contract, approval, validate_message, read_json, contract_sha256):
    if sha(Path(contract["path"])) != contract["sha256"] or sha(Path(approval["path"])) != approval["sha256"]:
        raise ValueError("Approved v2 inputs changed")
    receipt = validate_message("approval_receipt", read_json(approval["path"]))
    if (
        receipt["contract_sha256"] != contract_sha256(read_json(contract["path"]))
        or receipt["contract_sha256"] != contract["sha256"]
    ):
        raise ValueError("Approved v2 contract binding changed")


def _validate_tasks(config, v2):
    if config.get("protected_codex_permissions") is not True:
        raise ValueError("Project mode requires protected Codex permissions")
    if config.get("guest_leases"):
        raise ValueError("Guest access requires the project-specific broker")
    tasks = Path(config["tasks_file"]).resolve(strict=True) if config.get("tasks_file") else None
    if not v2:
        if not tasks or not tasks.is_file() or tasks.is_relative_to(Path(config["source_root"]).resolve()):
            raise ValueError("Keep task contracts outside the editable project")
        if not str(config.get("objective", "")).strip() or not config.get("test_commands"):
            raise ValueError("Project mode requires an objective and independent test commands")
    return tasks


def _check_path(name, root, tools, config):
    if not name.is_absolute() and (len(name.parts) != 1 or name.name in (".", "..")):
        raise ValueError("Unsafe project executable name: " + str(name))
    if name.is_absolute() and not any(
        name.is_relative_to(p)
        for p in [
            root,
            *tools,
            *[Path(t["path"]) for t in (config.get("project_qa") or {}).get("system_tools", [])],
        ]
    ):
        raise ValueError("Project executable outside pinned resources: " + str(name))


def _check_overlap(path, trusted_roots, i):
    if any(path.is_relative_to(other) or other.is_relative_to(path) for other in trusted_roots[:i]):
        raise ValueError("Pinned worker read roots must be distinct and non-overlapping")


def _verify_protected_paths(protected, boundaries):
    for path in protected:
        if any(path.is_relative_to(boundary) or boundary.is_relative_to(path) for boundary in boundaries):
            raise ValueError("Trusted inputs must be separate from editable source and state: " + str(path))


def _suite_checks(suite, config, v2):
    checks = (suite or {}).get("checks", [])
    binding = config.get("approved_plan") or {}
    deferred = bool(
        binding
        and json.loads(Path(binding["path"]).read_text(encoding="utf-8-sig"))
        .get("adoption", {})
        .get("version")
        == 3
    )
    if (
        not checks
        and not (config.get("native_qa") or {}).get("checks")
        and not deferred
        and (suite or not v2)
    ):
        raise ValueError("Protected suite requires at least one check")
    return checks


def _validate_suite_command(argv, check):
    if not any("{suite}" in arg for arg in argv[1:]):
        raise ValueError("Protected checks must reference the pinned suite")
    if type(check.get("minimum")) is not int or check["minimum"] < 1:
        raise ValueError("Protected checks require a positive minimum test count")


def _expected_requirements(check):
    ids = check.get("requirement_ids")
    if ids is not None and (not gov.string_list(ids) or not ids or len(ids) != len(set(ids))):
        raise ValueError("Protected check requirement_ids must be unique IDs")
    runner = check.get("runner", "blackbox-unittest")
    if runner != "blackbox-unittest":
        raise ValueError(
            "Project protected checks require blackbox-unittest; migrate direct candidate imports to supervisor_blackbox.check"
        )
    expected = check.get("expected_tests")
    if not expected:
        raise ValueError(
            "Protected checks require explicit expected_tests; use tools/prepare.py migrate-profile"
        )
    if (
        not gov.string_list(expected)
        or len(expected) < check["minimum"]
        or len(set(expected)) != len(expected)
    ):
        raise ValueError("Protected identities must be unique and meet the minimum")
    return expected


def _validate_pattern(check):
    if check.get("pattern") and re.compile(check["pattern"], re.MULTILINE).groups != 1:
        raise ValueError("Test count pattern must have one capture group")


def validate(config):
    from project_commands import working_directories
    working_directories(config)
    v2 = config.get("profile_version") == 2
    if not v2:
        approved_plan.verify_profile(config)
    else:
        from supervisor.project_contract import read_json, contract_sha256, validate_message
        contract = config["contract"]
        approval = config["approval"]
        _verify_contract(contract, approval, validate_message, read_json, contract_sha256)
    tasks = _validate_tasks(config, v2)
    if v2 and not config.get("execution_worker"):
        return
    root = Path(config["execution_worker"]["root"]).resolve()
    tools = [Path(item["root"]).resolve() for item in config["execution_worker"].get("toolchains", [])]
    allowed = Path(config.get("toolchain_root", Path(config["state_dir"]) / "toolchains")).resolve()
    if not root.is_relative_to(allowed):
        raise ValueError("Runtime is outside the configured toolchain root")
    for group in ("validation_commands", "test_commands"):
        for argv in config.get(group, []):
            name = Path(argv[0])
            _check_path(name, root, tools, config)
    suite = config.get("protected_suite")
    if not suite and not v2:
        raise ValueError("Project mode requires an operator-pinned protected_suite; provision with tools/prepare.py project --protected-suite DIR --protected-checks FILE")
    suite_root = Path(suite["root"]).resolve(strict=True) if suite else None
    boundaries = [Path(config["source_root"]).resolve(), Path(config["state_dir"]).resolve() / "runs"]
    trusted_roots = [root, *tools]
    protected = [root, Path(config["execution_worker"]["manifest"]).resolve()]
    if suite:
        trusted_roots.append(suite_root)
        protected.extend([suite_root, Path(suite["manifest"]).resolve()])
    if tasks:
        protected.append(tasks)
    if config.get("requirements_file"):
        protected.append(Path(config["requirements_file"]).resolve(strict=True))
    for item, tool in zip(config["execution_worker"].get("toolchains", []), tools):
        protected.extend((tool, Path(item["manifest"]).resolve()))
    if (config.get("change_qa") or {}).get("dependency_manifest"):
        import change_qa
        change_qa.mappings(config)
        protected.append(Path(config["change_qa"]["dependency_manifest"]["path"]).resolve(strict=True))
    for item in (config.get("project_qa") or {}).get("read_roots", []):
        # Resource contents are checked at preparation and at the readiness/use
        # boundary. Keep the profile inspectable while a resource is missing.
        read_root = Path(item["path"]).resolve()
        trusted_roots.append(read_root)
        protected.extend([read_root, Path(item["manifest"]).resolve()])
    if config.get("npm_dependencies"):
        npm = config["npm_dependencies"]
        protected.extend([Path(npm["path"]).resolve(), Path(npm["manifest"]).resolve()])
    for item in config.get("locked_dependencies", []):
        protected.extend([Path(item["cache"]).resolve(), Path(item["cache_manifest"]).resolve()])
    for i, path in enumerate(trusted_roots):
        _check_overlap(path, trusted_roots, i)
    _verify_protected_paths(protected, boundaries)
    if suite:
        verify_inventory(suite_root, suite["manifest"], suite["sha256"])
    check_artifacts.declarations(config)
    checks = _suite_checks(suite, config, v2)
    system = system_tools(config) if checks else []

    def check_identities(expected, suite_root):
        nonlocal path
        for identity in expected:
            filename, classname, method = identity.split("::")
            path = relative_file(suite_root, filename)
            if (
                not path.is_file()
                or path.suffix != ".py"
                or not classname.isidentifier()
                or not method.startswith("test")
            ):
                raise ValueError("Invalid protected unittest identity")

    for check in checks:
        argv = check["argv"]
        executable(root, argv[0], tools, system)
        _validate_suite_command(argv, check)
        expected = _expected_requirements(check)
        check_identities(expected, suite_root)
        _validate_pattern(check)


def selected_checks(config, requirement_ids=None):
    return [check for check in (config.get("protected_suite") or {}).get("checks", [])
            if requirement_ids is None or not check.get("requirement_ids") or
            set(check["requirement_ids"]) & set(requirement_ids)]


def protected_commands(config, requirement_ids=None):
    suite = config.get("protected_suite") or {}
    return [([arg.replace("{suite}", suite["root"]) for arg in check["argv"]],
             {"pattern": check.get("pattern"), "minimum": check["minimum"],
              "expected_tests": check.get("expected_tests"), "runner": check.get("runner", "blackbox-unittest")})
            for check in selected_checks(config, requirement_ids)]


# Executed by the pinned interpreter in isolated mode. Test modules come only
# from the operator inventory; candidate modules are available to assertions.
UNITTEST_DRIVER = """
import importlib.util
import json
import pathlib
import sys
import unittest

root = pathlib.Path(sys.argv[1])
candidate = pathlib.Path.cwd()
expected = json.loads(sys.argv[2])
suite = unittest.TestSuite()
for identity in expected:
    filename, classname, method = identity.split("::")
    path = root / filename
    spec = importlib.util.spec_from_file_location("protected_" + path.stem, path)
    module = importlib.util.module_from_spec(spec)
    sys.path.extend([str(candidate / "src"), str(candidate)])
    try:
        spec.loader.exec_module(module)
    finally:
        del sys.path[-2:]
    suite.addTest(getattr(module, classname)(method))
sys.path.extend([str(candidate / "src"), str(candidate)])
result = unittest.TextTestRunner(verbosity=2).run(suite)
if not result.wasSuccessful() or result.skipped or result.expectedFailures or result.unexpectedSuccesses:
    sys.exit(1)
if result.testsRun != len(expected):
    sys.exit(1)
print("SUPERVISOR_UNITTEST_RESULT " + json.dumps({"identities": expected, "count": result.testsRun}))
"""


def protected_result(log, rule):
    prefix = "SUPERVISOR_UNITTEST_RESULT "
    reports = [line[len(prefix):] for line in log.read_text(encoding="utf-8", errors="replace").splitlines()
               if line.startswith(prefix)]
    if len(reports) != 1:
        raise ValueError("Missing or ambiguous protected assertion report")
    result = json.loads(reports[0])
    expected = rule["expected_tests"]
    if result != {"identities": expected, "count": len(expected)}:
        raise ValueError("Protected assertion report differs from expected tests")
    return result["count"]


def generated_outputs(config):
    """Reviewed check-specific exact paths or bounded basename patterns."""
    from project_scope import canonical_scope
    declarations = (config.get("project_qa") or {}).get("generated_outputs", {})
    if not isinstance(declarations, dict):
        raise ValueError("Invalid generated output declarations")
    for stem, entries in declarations.items():
        if (not re.fullmatch(r"(?:validation_commands|test_commands|local-observation)-[0-9]+", stem)
                or not isinstance(entries, list) or len(entries) > 32):
            raise ValueError("Invalid generated output check")
        names = set()
        for entry in entries:
            if not isinstance(entry, dict) or type(entry.get("max_bytes")) is not int or not 0 <= entry["max_bytes"] <= 1024 * 1024:
                raise ValueError("Invalid generated output byte limit")
            fields = set(entry)
            if fields == {"path", "max_bytes"}:
                path = entry["path"]
                identity = ("path", path)
            elif fields == {"directory", "filename_pattern", "max_bytes", "max_files"}:
                path = entry["directory"]
                pattern = entry["filename_pattern"]
                if (not isinstance(pattern, str) or not 1 <= len(pattern) <= 128 or "/" in pattern
                        or type(entry["max_files"]) is not int or not 1 <= entry["max_files"] <= 16):
                    raise ValueError("Invalid generated output pattern boundary")
                try:
                    expression = re.compile(pattern)
                except re.error as exc:
                    raise ValueError("Invalid generated output pattern") from exc
                if expression.fullmatch("") or pattern in (".+", "^.+$", r"\w+", r"^\w+$"):
                    raise ValueError("Generated output pattern must select a specific filename family")
                identity = ("pattern", path, pattern)
            else:
                raise ValueError("Invalid generated output declaration")
            if path == "." or canonical_scope([path]) != [path] or path.endswith("/"):
                raise ValueError("Invalid generated output path")
            if identity in names:
                raise ValueError("Duplicate generated output declaration")
            names.add(identity)
    return declarations


def collect_generated(config, stem, work, files, evidence):
    verify_plain_tree(work)
    baseline = {os.path.normcase(name) for name in files}
    selected = {}
    for entry in generated_outputs(config).get(stem, []):
        if "path" in entry:
            paths = [relative_file(work, entry["path"])]
            limit = 1
        else:
            folder = relative_file(work, entry["directory"])
            pattern = re.compile(entry["filename_pattern"])
            paths = [path for path in folder.iterdir() if pattern.fullmatch(path.name)] if folder.is_dir() else []
            limit = entry["max_files"]
        paths = [path for path in paths if path.exists() and
                 os.path.normcase(path.relative_to(work).as_posix()) not in baseline]
        if len(paths) > limit:
            raise ValueError("Generated output exceeds approved file count")
        for path in paths:
            name = path.relative_to(work).as_posix()
            if (name in selected or not path.is_file() or path.stat().st_size > entry["max_bytes"]):
                raise ValueError("Generated output exceeds approved boundary or overlaps declarations: " + name)
            selected[name] = path
    if len(selected) > 32:
        raise ValueError("Generated output check exceeded total file count")
    records = []
    for name, path in sorted(selected.items()):
        saved = evidence / (stem + ".generated-" + str(len(records)))
        shutil.copyfile(path, saved)
        records.append({"path": name, "size": path.stat().st_size, "sha256": sha(saved),
                        "artifact": str(saved)})
        path.unlink()
    return records


def check_files(stage, work, files, *, check_source=True):
    verify_plain_tree(work)
    actual = {p.relative_to(work).as_posix() for p in work.rglob("*") if p.is_file()}
    expected_names = {name for name, value in files.items() if value is not None}
    if actual != expected_names:
        raise ValueError("QA workspace has missing or undeclared files: " +
                         repr(sorted(actual ^ expected_names)))
    for name, expected in files.items():
        source, copy = relative_file(stage, name), relative_file(work, name)
        if not matches_file(copy, expected) or (
                (check_source or expected is None) and not matches_file(source, expected)):
            reason = "Unexpected file in QA copy: " if expected is None else "QA source changed: "
            raise ValueError(reason + name)


def prepare_work(stage, work, files):
    """Copy only inventoried candidate files. Never inherit a previous command's workspace."""
    work.mkdir(parents=True, exist_ok=False)
    if _batch_inventories is None:
        verify_plain_tree(stage)
    for name, expected in files.items():
        if expected is None:
            continue
        source, dest = relative_file(stage, name), relative_file(work, name)
        if not source.is_file():
            raise ValueError("Candidate changed while preparing QA: " + name)
        dest.parent.mkdir(parents=True, exist_ok=True)
        import inventory
        inventory.materialize(source, dest)
    check_files(stage, work, files, check_source=_batch_inventories is None)


def remove_dependency_outputs(work, files, names):
    """Remove only generated directories with no inventoried candidate files."""
    verify_plain_tree(work)
    for directory, children, _ in os.walk(work, topdown=True):
        for name in list(children):
            path = Path(directory) / name
            relative = path.relative_to(work).as_posix() + "/"
            if name in names and not any(p.startswith(relative) and v is not None for p, v in files.items()):
                shutil.rmtree(path)
                children.remove(name)


def verify_stage(stage, files):
    verify_plain_tree(stage)
    for name, expected in files.items():
        path = relative_file(stage, name)
        if not matches_file(path, expected):
            raise ValueError("Pinned candidate stage changed: " + name)


def test_count(log, pattern, minimum):
    """A trusted runner must emit exactly one count matching the configured expression."""
    if type(minimum) is not int or minimum < 1:
        raise ValueError("Invalid minimum test count")
    matches = list(re.finditer(pattern, log.read_text(encoding="utf-8", errors="replace"), re.MULTILINE))
    if len(matches) != 1:
        raise ValueError("Missing or ambiguous test count")
    count = int(matches[0].group(1))
    if count < minimum:
        raise ValueError("Insufficient tests executed")
    return count


def classify_unittest_command(output, code):
    import unittest_observation
    try:
        unittest_observation.validate_command(output, code)
    except ValueError:
        return code or 1, True
    return code, False


def _validate_stage(stage, cycle, state):
    if stage.name != "stage" or cycle.parent != state / "runs":
        raise ValueError("QA requires a recorded supervisor stage")


def _verify_target(target, plan, config):
    if (
        target["source_id"] != os.environ["AGENCY_SOURCE_ID"]
        or target["tree_id"] != os.environ["AGENCY_TREE_ID"]
        or plan["task_id"] != os.environ["AGENCY_TASK_ID"]
    ):
        raise ValueError("QA plan belongs to a different candidate or task")
    if plan.get("configuration_sha256") != check_configuration(config):
        raise ValueError("Worker configuration differs from the frozen QA plan")


def _resolve_program(config, root, argv, stage):
    tools = [
        Path(item["root"]).resolve(strict=True) for item in config["execution_worker"].get("toolchains", [])
    ]
    system = system_tools(config)
    program = executable(root, argv[0], tools, system)
    if _batch_inventories is None:
        verify_plain_tree(stage)
    return tools, program


def _check_selection(selection, original_rule, argv, original_argv):
    if (
        not selection
        or len(set(selection)) != len(selection)
        or not set(selection) <= set(original_rule["expected_tests"])
        or argv != original_argv
    ):
        raise ValueError("Invalid protected reproduction selection")


def _verify_command(pairs, argv, rule, expected_rule):
    if not pairs or argv != pairs[0][0] or rule != expected_rule:
        raise ValueError("Diagnostic worker plan changed")


def _blackbox_mode(rule, stage, work, plan):
    blackbox = bool(rule and rule.get("runner") == "blackbox-unittest")
    if not blackbox:
        prepare_work(stage, work, plan["files"])
    return blackbox


def _prepare_npm(npm, blackbox, work):
    if npm and not blackbox:
        overlay = verify_inventory(npm["path"], npm["manifest"], npm["sha256"])
        project = (work / npm["directory"]).resolve(strict=True)
        if not project.is_relative_to(work.resolve()):
            raise ValueError("npm project escaped candidate")
        if any(sha(project / name) != digest for name, digest in npm["inputs"].items()):
            raise ValueError("Candidate npm lock changed; prepare a new authorized dependency overlay")
        if (project / "node_modules").exists():
            raise ValueError("Candidate already contains node_modules")
        shutil.copytree(overlay / "node_modules", project / "node_modules")


def _collect_paths(tools):
    return [p for tool in tools for p in (tool, tool / "bin") if p.is_dir()]


def _validate_rule(rule):
    if rule and not rule.get("expected_tests"):
        raise ValueError("Migrate protected check to explicit expected_tests identities before execution")


def _run_blackbox(suite, rule, execute, config, diagnostic):
    return protected_blackbox.run_suite(
        suite["root"],
        rule["expected_tests"],
        execute,
        restricted=config.get("profile_version") == 2
        or bool(config.get("approved_plan"))
        or bool(diagnostic),
        sources={diagnostic["identity"]: diagnostic["source"]} if diagnostic else None,
    )


def _verify_dependencies(cwd, work, config, relative_cwd):
    if not cwd.is_dir() or not cwd.is_relative_to(work.resolve()):
        raise ValueError("Project command working directory is not in the candidate")
    dependency = [item for item in config.get("locked_dependencies", []) if item["directory"] == relative_cwd]
    if len(dependency) > 1:
        raise ValueError("Multiple locked dependency contracts for one command")
    return dependency


def _check_input(path, cwd, expected, name):
    if not path.is_relative_to(cwd) or sha(path) != expected:
        raise ValueError("Candidate dependency lock changed: " + name)


def _dotnet_runner(kind, program, actual):
    return (
        kind == "dotnet"
        and program.name.lower() in ("dotnet", "dotnet.exe")
        and len(actual) > 1
        and actual[1] in ("test", "build")
    )


def _pytest_target(actual):
    return [actual[2]] if len(actual) > 2 and not actual[2].startswith("-") else []


def _needs_pytest_report(pytest_options):
    return pytest_options is not None and not any(
        arg.split("=", 1)[0] in ("--junitxml", "--junit-xml") for arg in pytest_options
    )


def _add_reporting(pytest_options, actual):
    if not any(arg.startswith("-r") for arg in pytest_options):
        actual.extend(["-r", "fEX"])


def _configure_pytest(pytest_options, observation, env, actual, cwd):
    if pytest_options is not None:
        if observation:
            # Observation selection is explicit even if candidate defaults
            # would collect or deselect cases.
            env.pop("PYTEST_ADDOPTS", None)
            env.pop("PYTEST_PLUGINS", None)
            actual.extend(["--rootdir=" + str(cwd), "-o", "addopts=", "-o", "xfail_strict=true"])
        actual.extend(["-p", "no:cacheprovider"])


def _check_generated_files(npm, dependency, work, plan):
    generated = {"node_modules"} if npm else set()
    if dependency:
        generated.update(
            {"dotnet": {"obj", "bin"}, "gradle": {".gradle", "build"}, "cargo": {"target"}}[
                dependency[0]["kind"]
            ]
        )
    if generated:
        remove_dependency_outputs(work, plan["files"], generated)


def _selected_cases(reported_ids):
    return [identity for identity in reported_ids if identity]


def _reported_cases(reported_ids, pytest_cases):
    return [
        identity
        for identity, row in zip(reported_ids, pytest_cases)
        if identity and row["outcome"] in ("failure", "error")
    ]


def _check_reproduction_selection(selection, config, plan, stem, argv, rule):
    if selection is not None:
        pairs = protected_commands(config, plan.get("protected_requirement_ids"))
        i = int(stem.removeprefix("protected_commands-"))
        original_argv, original_rule = pairs[i]
        _check_selection(selection, original_rule, argv, original_argv)
        expected_rule = dict(original_rule, expected_tests=selection, minimum=len(selection))
        if rule != expected_rule:
            raise ValueError("Protected reproduction rule changed")


def _resolve_diagnostic(plan, stem, config, argv, rule):
    diagnostic = None
    if plan.get("diagnostic_probes") and stem.startswith("protected_commands-"):
        import change_qa

        pairs = protected_commands(config, plan.get("protected_requirement_ids"))
        index = int(stem.removeprefix("protected_commands-")) - len(pairs)
        if index >= 0:
            compiled = change_qa.probe_rules(
                config,
                plan["diagnostic_probes"],
                set(plan.get("diagnostic_allowed_ids", plan["protected_requirement_ids"])),
            )
            diagnostic = compiled[index]
            expected_rule = {
                "runner": "blackbox-unittest",
                "minimum": 1,
                "expected_tests": [diagnostic["identity"]],
                "pattern": None,
            }
            _verify_command(pairs, argv, rule, expected_rule)
    return diagnostic


def _run(config, stem, timeout, *, observation=False):
    state = Path(config["state_dir"]).resolve(strict=True)
    stage = Path(os.environ["AGENCY_STAGE"]).resolve(strict=True)
    cycle = stage.parent
    _validate_stage(stage, cycle, state)
    evidence = cycle / "evidence"
    plan_path = evidence / ((stem + "-plan.json") if observation else "project-qa-plan.json")
    plan = json.loads(plan_path.read_text(encoding="utf-8"))
    target = plan["candidate"]
    _verify_target(target, plan, config)
    argv = plan["commands"][stem]
    root = runtime(config)
    tools, program = _resolve_program(config, root, argv, stage)
    scratch = project_scratch.allocate(config, evidence, stem)
    boundary = dict(boundary_dir=evidence / "worker-boundaries", directory_metadata=[scratch.parent])
    work = scratch / "project"
    rule = plan.get("count_rules", {}).get(stem)
    selection = plan.get("protected_test_selections", {}).get(stem)
    _check_reproduction_selection(selection, config, plan, stem, argv, rule)
    diagnostic = _resolve_diagnostic(plan, stem, config, argv, rule)
    blackbox = _blackbox_mode(rule, stage, work, plan)
    readonly = [root, *tools]
    paths = [work / "src", work]
    npm = config.get("npm_dependencies")
    _prepare_npm(npm, blackbox, work)
    suite = config.get("protected_suite")
    extra_roots = verified_read_roots(config)
    readonly.extend(extra_roots)
    paths.extend(extra_roots)
    rows = check_artifacts.declarations(config)
    if plan.get("check_artifacts", []) != rows:
        raise ValueError("Artifact declarations differ from the frozen plan")
    inputs, outputs, transfers = check_artifacts.prepare_inputs(
        evidence, scratch, stem, plan, sha(plan_path), rows)
    tool_paths = _collect_paths(tools)
    tool_paths.extend(p.parent for p in system_tools(config))

    def build_environment():
        return dict(
            os.environ,
            AGENCY_ARTIFACT_INPUT=str(inputs),
            AGENCY_ARTIFACT_OUTPUT=str(outputs),
            PATH=os.pathsep.join(map(str, (program.parent, root, *tool_paths))),
            PYTHONPATH=os.pathsep.join(str(p) for p in paths if p.is_dir()),
            PYTHONDONTWRITEBYTECODE="1",
            PYTHONNOUSERSITE="1",
        )

    env = build_environment()
    log = evidence / (stem + ".worker.log")
    relative_cwd = None  # Protected host assertions have no candidate command directory.
    actual = [str(program), *argv[1:]]
    failure_report = None
    case_report = None
    calls = []
    worker_metrics = {}
    count = None
    identities = None
    calls_by_test = None
    failed_identities = None
    assertion_observations = None
    protected_infrastructure_error = False
    _validate_rule(rule)

    def validate_request():
        if request["cwd"] != "." or not request.get("fresh_execution"):
            raise ValueError("Failure reproduction must execute freshly at the candidate root")

    def record_released_timeout():
        if observation or rule or isolated_worker.pending(cycle):
            raise
        for path in (evidence / "worker-boundaries").glob("*.json"):
            record = json.loads(path.read_text(encoding="utf-8"))
            if record.get("scratch") == str(scratch) and timeout_boundary_released(record):
                gov.atomic(
                    evidence / (stem + ".timeout.json"),
                    {
                        "stem": stem,
                        "candidate": target,
                        "task_id": plan["task_id"],
                        "plan_sha256": sha(plan_path),
                        "boundary": str(path),
                        "boundary_sha256": sha(path),
                    },
                )
                return CHECK_TIMEOUT_EXIT
        raise

    if rule and rule["runner"] == "blackbox-unittest":
        deadline = time.monotonic() + timeout
        def execute(command, test_identity):
            if (not gov.string_list(command) or not command or len(calls) >= 100):
                raise ValueError("Invalid or excessive protected candidate calls")
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise TimeoutError("Protected assertion deadline exhausted")
            call_stem = stem + "-call-" + str(len(calls))
            call_scratch = project_scratch.allocate(config, evidence, call_stem)
            call_boundary = dict(boundary_dir=evidence / "worker-boundaries", directory_metadata=[call_scratch.parent])
            call_work = call_scratch / "project"
            prepare_work(stage, call_work, plan["files"])
            call_program = executable(root, command[0], tools, system_tools(config))
            call_env = dict(env)
            for key in ("AGENCY_ARTIFACT_INPUT", "AGENCY_ARTIFACT_OUTPUT"):
                call_env.pop(key, None)
            call_env["PYTHONPATH"] = os.pathsep.join(str(p) for p in [call_work / "src", call_work, *readonly] if p.is_dir())
            call_log = evidence / (call_stem + ".worker.log")
            call_argv = [str(call_program), *command[1:]]
            call_record = {"test_identity": test_identity, "command": call_argv,
                           "purpose": "diagnostic" if diagnostic else "corroboration" if selection else "verification",
                           "status": "inconclusive"}
            calls.append(call_record)
            call_started = time.monotonic()
            try:
                call_code = isolated_worker.run(call_argv, cwd=call_work, scratch=call_scratch,
                                               readonly=readonly, env=call_env, log=call_log,
                                               timeout=remaining, writable_cwd=True, metrics=worker_metrics, **call_boundary)
            except Exception as exc:
                call_record["error"] = str(exc)[:1000]
                raise
            finally:
                call_record["seconds"] = round(time.monotonic() - call_started, 3)
                if call_log.is_file():
                    call_record.update(log=str(call_log), log_sha256=sha(call_log))
            try:
                check_files(stage, call_work, plan["files"], check_source=_batch_inventories is None)
                if isolated_worker.pending(cycle) or call_log.stat().st_size > 1024 * 1024:
                    raise ValueError("Protected candidate boundary or output exceeds limits")
            except Exception as exc:
                call_record["error"] = str(exc)[:1000]
                raise
            call_record.update(exit_code=call_code, status="completed")
            return SimpleNamespace(exit_code=call_code, output=call_log.read_text(encoding="utf-8", errors="replace"))
        actual = ["trusted-host-unittest", suite["root"], *rule["expected_tests"]]
        result = _run_blackbox(suite, rule, execute, config, diagnostic)
        code = 0 if result.passed else 1
        identities = result.identities
        calls_by_test = result.calls_by_test
        failed_identities = result.failed_identities
        assertion_observations = result.observations
        protected_infrastructure_error = result.infrastructure_error
        count = result.count if result.passed else None
        log.write_text(result.log + "\nTrusted candidate call counts: " + json.dumps(result.calls_by_test), encoding="utf-8")
    else:
        if rule:
            raise ValueError("Protected project checks must execute through the trusted blackbox runner")
        from project_commands import working_directories
        group, _, index = stem.rpartition("-")
        if observation:
            from local_observation import validate, validate_entrypoint
            request = plan["observation"]
            validate(request, {request["requirement_id"]})
            validate_entrypoint(request, plan["files"])
            if argv != request["argv"]:
                raise ValueError("Local observation command differs")
            relative_cwd = request["cwd"]
        else:
            relative_cwd = working_directories(config)[group][int(index)]
        cwd = (work / relative_cwd).resolve(strict=True)
        dependency = _verify_dependencies(cwd, work, config, relative_cwd)
        if dependency:
            item = dependency[0]
            for name, expected in item["inputs"].items():
                path = (cwd / name).resolve(strict=True)
                _check_input(path, cwd, expected, name)
            cache = verify_inventory(item["cache"], item["cache_manifest"], item["cache_sha256"])
            local_cache = scratch / "dependency-cache"
            shutil.copytree(cache, local_cache)
            kind = item["kind"]
            def options(*values):
                index = actual.index("--") if "--" in actual else len(actual)
                actual[index:index] = values
            if kind == "cargo" and program.name.lower() in ("cargo", "cargo.exe"):
                env["CARGO_HOME"] = str(local_cache)
                env["CARGO_TARGET_DIR"] = str(scratch / "cargo-target")
                options("--locked", "--offline")
            elif kind == "gradle" and "org.gradle.wrapper.GradleWrapperMain" in actual:
                env["GRADLE_USER_HOME"] = str(local_cache)
                options("--offline", "--dependency-verification", "strict")
            elif _dotnet_runner(kind, program, actual):
                env["NUGET_PACKAGES"] = str(scratch / "nuget-packages")
                env["DOTNET_CLI_TELEMETRY_OPTOUT"] = "1"
                target = _pytest_target(actual)
                restore = [actual[0], "restore", *target, "--locked-mode", "--source", str(local_cache),
                           "--packages", env["NUGET_PACKAGES"], "-p:NuGetAudit=false"]
                started = time.monotonic()
                result = isolated_worker.run(restore, cwd=cwd, scratch=scratch, readonly=readonly, env=env,
                    log=evidence / (stem + ".restore.log"), timeout=timeout, writable_cwd=True, metrics=worker_metrics, **boundary)
                if result:
                    raise ValueError("Locked offline .NET restore failed; see " + stem + ".restore.log")
                timeout = max(0, timeout - (time.monotonic() - started))
                options("--no-restore")
            else:
                raise ValueError("Locked dependency contract does not match project command")
        from local_observation import pytest_args, pytest_report, pytest_node_id
        pytest_cases = None
        report = None
        pytest_options = pytest_args(argv)
        if _needs_pytest_report(pytest_options):
            report = scratch / "supervisor-pytest.xml"
            actual.extend(["--junitxml=" + str(report), "-o", "junit_family=xunit1"])
            _add_reporting(pytest_options, actual)
            # The trusted plugin records phase outcomes even when pytest suppresses
            # its terminal summary. JUnit alone represents XPASS as a pass.
            import uuid
            probe_root = evidence / (stem + ".pytest-probe")
            probe_root.mkdir(exist_ok=False)
            module = "_supervisor_pytest_" + uuid.uuid4().hex
            probe = probe_root / (module + ".py")
            probe.write_bytes(Path(__file__).with_name("pytest_case_probe.py").read_bytes())
            probe_hash = sha(probe)
            readonly.append(probe_root)
            env["PYTHONPATH"] = str(probe_root) + os.pathsep + env["PYTHONPATH"]
            case_report = scratch / "supervisor-pytest-cases.json"
            env["SUPERVISOR_PYTEST_CASES"] = str(case_report)
            actual.extend(["-p", module])
        _configure_pytest(pytest_options, observation, env, actual, cwd)
        failure_report = None
        if observation and request.get("failure_reproduction"):
            import failure_probe
            validate_request()
            program_text = failure_probe.validate_program(argv, plan["files"])
            probe_root = evidence / (stem + ".failure-probe")
            probe_root.mkdir(exist_ok=False)
            probe = probe_root / "failure_probe.py"
            probe.write_bytes(Path(failure_probe.__file__).read_bytes())
            probe_hash = sha(probe)
            readonly.append(probe_root)
            actual = [str(program), "-I", "-B", str(probe), program_text]
        try:
            code = isolated_worker.run(actual, cwd=cwd, scratch=scratch,
                                       readonly=readonly, env=env, log=log, timeout=timeout,
                                       writable_cwd=True, metrics=worker_metrics, **boundary)
        except TimeoutError:
            # Only direct local commands with an actual stopped/drained worker
            # may produce a retry receipt. The candidate cannot write here.
            return record_released_timeout()
        _check_generated_files(npm, dependency, work, plan)
    collection_error = protected_infrastructure_error
    pytest_evidence = {}

    def collection_failed(pytest_cases):
        return (
            code not in (0, 1)
            or any(row["outcome"] == "error" for row in pytest_cases)
            or (code == 0 and any(row["outcome"] == "failure" for row in pytest_cases))
        )

    def check_case_report():
        if not case_report or not case_report.is_file() or sha(probe) != probe_hash:
            raise ValueError("Pytest phase evidence unavailable")

    def apply_collection_error(collection_error):
        nonlocal code
        if collection_error:
            code = code or 1

    if not rule and report is not None:
        try:
            pytest_cases = pytest_report(report)
            saved_report = evidence / (stem + ".pytest.xml")
            shutil.copyfile(report, saved_report)
            pytest_evidence = {"pytest_cases": pytest_cases, "pytest_report": str(saved_report),
                               "pytest_report_sha256": sha(saved_report)}
            collection_error = (collection_failed(pytest_cases))
            reported_ids = [pytest_node_id(row) for row in pytest_cases]
            identities = _selected_cases(reported_ids)
            failed_identities = _reported_cases(reported_ids, pytest_cases)
            from local_observation import pytest_outcomes
            check_case_report()
            saved_cases = evidence / (stem + ".pytest-cases.json")
            shutil.copyfile(case_report, saved_cases)
            outcomes = pytest_outcomes(json.loads(saved_cases.read_text(encoding="utf-8")), pytest_cases)
            pytest_evidence.update(pytest_cases_report=str(saved_cases), pytest_cases_report_sha256=sha(saved_cases))
            pytest_evidence["pytest_test_outcomes"] = outcomes
        except (OSError, ValueError, __import__("xml.etree.ElementTree", fromlist=["ParseError"]).ParseError):
            collection_error = True
        apply_collection_error(collection_error)
    unittest_summary = None
    if not rule:
        import unittest_observation
        if unittest_observation.supported(argv):
            output = log.read_text(encoding="utf-8", errors="replace")
            unittest_summary = unittest_observation.command_summary(output)
            code, collection_error = classify_unittest_command(output, code)
    integrity_error = None
    generated_records = []

    def verify_generated_files():
        nonlocal integrity_error, generated_records
        if not blackbox:
            try:
                generated_records = collect_generated(config, stem, work, plan["files"], evidence)
                check_files(stage, work, plan["files"], check_source=_batch_inventories is None)
            except (OSError, ValueError) as exc:
                integrity_error = str(exc)

    verify_generated_files()

    def seal_probe(failure_probe):
        if sha(probe) != probe_hash:
            raise ValueError("Trusted failure probe changed")
        sealed = failure_probe.seal_report(scratch, work, plan["files"], target, sha(plan_path), argv)
        if (sealed["status"] == "completed") != (code == 0):
            raise ValueError("Trusted failure probe exit differs")
        return sealed


    def write_failure_probe():
        nonlocal failure_report
        if observation and request.get("failure_reproduction"):
            import failure_probe

            sealed = seal_probe(failure_probe)
            report_path = evidence / (stem + ".failure-probe.json")
            gov.atomic(report_path, sealed)
            failure_report = {"path": str(report_path), "sha256": sha(report_path)}

    write_failure_probe()
    command_exit_code = code

    def apply_integrity_result(integrity_error, collection_error):
        nonlocal code
        if integrity_error:
            collection_error = True
            code = code or 1
        return collection_error

    collection_error = apply_integrity_result(integrity_error, collection_error)

    def collect_artifacts(cycle, inputs, outputs, transfers, rows):
        if isolated_worker.pending(cycle):
            raise ValueError("QA worker has an unreleased boundary")
        return check_artifacts.finish(inputs, outputs, transfers, rows, stem) if code == 0 else {}

    artifacts = collect_artifacts(cycle, inputs, outputs, transfers, rows)

    def write_worker_record():
        gov.atomic(
            evidence / (stem + ".worker.json"),
            {
                "version": 2,
                "task_id": plan["task_id"],
                "candidate": target,
                "command": argv,
                "command_working_directory": relative_cwd,
                "executed_command": actual,
                "exit_code": code,
                "log": str(log),
                "log_sha256": sha(log),
                "worker_released": True,
                "test_count": count,
                "expected_tests": rule.get("expected_tests") if rule else None,
                "executed_test_identities": identities,
                "failed_test_identities": failed_identities,
                **({"failure_probe_report": failure_report} if failure_report else {}),
                "candidate_calls": calls,
                "calls_by_test": calls_by_test,
                "assertion_observations": assertion_observations,
                "attempt": {
                    "purpose": "diagnostic"
                    if diagnostic
                    else "corroboration"
                    if selection is not None
                    else "verification",
                    "outcome": "inconclusive" if collection_error else "passed" if code == 0 else "failed",
                    "candidate": target,
                    "tests": rule.get("expected_tests") if rule else None,
                },
                "collection_error": collection_error,
                "unittest_summary": unittest_summary,
                "worker_metrics": worker_metrics,
                "plan_sha256": sha(plan_path),
                "artifacts": artifacts,
                "artifact_inputs": transfers,
                **pytest_evidence,
                "command_exit_code": command_exit_code,
                "integrity_error": integrity_error,
                "generated_outputs": generated_records,
            },
        )

    write_worker_record()
    return 0


CHECK_TIMEOUT_EXIT = 124


def timeout_boundary_released(record):
    return (record.get("state") == "released" and record.get("timed_out") is True
            and record.get("job_drained") is True and bool(record.get("pid"))
            and not record.get("unsafe"))


def verified_check_timeout(config, cycle, stem):
    """Validate a trusted local timeout checkpoint, never a candidate exit code."""
    cycle = Path(cycle)
    evidence = cycle / "evidence"
    receipt = evidence / (stem + ".timeout.json")
    try:
        document = json.loads(receipt.read_text(encoding="utf-8"))
        boundary = Path(document["boundary"])
        if (boundary.resolve().parent != (evidence / "worker-boundaries").resolve()
                or sha(boundary) != document["boundary_sha256"]
                or isolated_worker.pending(cycle)):
            return None
        record = json.loads(boundary.read_text(encoding="utf-8"))
        scratch = Path(record["scratch"])
        name = "project-worker-" + stem
        if (scratch.name != name and not re.fullmatch(re.escape(name) + "-[a-f0-9]{32}", scratch.name)):
            return None
        path, plan = isolated_worker.project_plan_for_scratch(scratch, cycle, config)
        if (not timeout_boundary_released(record) or path != evidence / "project-qa-plan.json"
                or document["stem"] != stem or stem not in plan["commands"]
                or document["plan_sha256"] != sha(path) or document["candidate"] != plan["candidate"]
                or document["task_id"] != plan["task_id"]):
            return None
        return {"stem": stem, "path": str(receipt), "sha256": sha(receipt)}
    except (OSError, ValueError, KeyError, TypeError):
        return None


def run(config, stem, timeout, *, observation=False):
    import inventory
    started = time.monotonic()
    with inventory.measure() as counters:
        result = _run(config, stem, timeout, observation=observation)
    if result == CHECK_TIMEOUT_EXIT:
        return result
    stage = Path(os.environ["AGENCY_STAGE"])
    record_path = stage.parent / "evidence" / (stem + ".worker.json")
    record = json.loads(record_path.read_text(encoding="utf-8"))
    record["resources"] = dict(counters, **record.get("worker_metrics", {}), worker_seconds=round(time.monotonic() - started, 3),
                               appcontainer_launches=(len(record.get("candidate_calls", []))
                                   if record["executed_command"][0] == "trusted-host-unittest" else 1))
    gov.atomic(record_path, record)
    return result


def main():
    import agency
    parser = argparse.ArgumentParser()
    parser.add_argument("--config", required=True, type=Path)
    selection = parser.add_mutually_exclusive_group(required=True)
    selection.add_argument("--stem")
    selection.add_argument("--stems", help="Comma-separated bounded protected check names")
    selection.add_argument("--observation", help="Bound independent local observation name")
    parser.add_argument("--timeout", required=True, type=float)
    args = parser.parse_args()
    stems = args.stems.split(",") if args.stems else [args.stem or args.observation]
    if (not 1 <= len(stems) <= 16 or len(set(stems)) != len(stems) or
            any(not stem or any(c not in "abcdefghijklmnopqrstuvwxyz_0123456789-" for c in stem)
                for stem in stems)):
        raise ValueError("Invalid QA check name")
    if not args.stems:
        return run(agency.config_from(args.config), stems[0], args.timeout, observation=bool(args.observation))
    global _batch_inventories
    import inventory
    _batch_inventories = {}
    stage = plan = None
    started = time.monotonic()
    with inventory.measure() as boundary:
        try:
            config = agency.config_from(args.config)
            stage = Path(os.environ["AGENCY_STAGE"]).resolve(strict=True)
            plan = json.loads((stage.parent / "evidence" / "project-qa-plan.json").read_text(encoding="utf-8"))
            verify_stage(stage, plan["files"])
            deadline = time.monotonic() + args.timeout
            for stem in stems:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise TimeoutError("Protected batch deadline exhausted")
                run(config, stem, remaining)
        finally:
            inventories = _batch_inventories
            _batch_inventories = None
            if stage is not None and plan is not None:
                verify_stage(stage, plan["files"])
            for (root, manifest, expected) in inventories:
                _verify_inventory(root, manifest, expected)
    gov.atomic(stage.parent / "evidence" / (stems[0] + ".batch-metrics.json"),
               dict(boundary, seconds=round(time.monotonic() - started, 3)))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
