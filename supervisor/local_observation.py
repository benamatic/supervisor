"""Independent, bounded local observations of an exact staged candidate."""
import ast
import re
import xml.etree.ElementTree as ET
from pathlib import Path
import sys


def matches(actual, request):
    actual = actual.strip()
    expected = request["expected"]
    return actual == expected.strip() if request["operator"] == "equal" else expected in actual


def pin_python(request, config):
    """Resolve a model's Python command to the operator-pinned interpreter."""
    argv = request.get("argv")
    if isinstance(argv, list) and argv and isinstance(argv[0], str) and Path(argv[0]).name.lower() in (
            "python", "python.exe", "python3", "python3.exe"):
        import project_runner
        root = Path(config["execution_worker"]["root"])
        executable = project_runner.executable(root, "python.exe")
        if Path(argv[0]).parent != Path(".") and Path(argv[0]).resolve() != executable.resolve():
            raise ValueError("Observation names an unapproved Python interpreter")
        argv = [str(executable), *argv[1:]]
        if "-m" in argv and argv[argv.index("-m") + 1:argv.index("-m") + 2] == ["unittest"] and "-v" not in argv:
            argv.insert(argv.index("-m") + 2, "-v")
        request = dict(request, argv=argv)
    return request


def pytest_args(argv):
    """Recognize only interpreter module invocations."""
    if Path(argv[0]).name.lower() not in ("python", "python.exe", "python3", "python3.exe"):
        return None
    args = list(argv[1:])
    while args and args[0] in ("-B", "-u"):
        args.pop(0)
    return args[2:] if args[:2] == ["-m", "pytest"] else None


def pytest_selections(request, files=None):
    from pathlib import PurePosixPath
    from project_scope import canonical_scope
    args = pytest_args(request["argv"])
    if args is None:
        return None
    selected = []
    while args:
        arg = args.pop(0)
        if arg in ("-q", "-v", "-vv", "--quiet", "--verbose"):
            continue
        if arg == "-p" and args[:1] == ["no:cacheprovider"]:
            args.pop(0)
            continue
        filename, *nodes = arg.split("::")
        canonical_scope([filename])
        if (not filename.endswith(".py") or filename != PurePosixPath(filename).as_posix()
                or filename.startswith("-") or len(nodes) > 2
                or any(not re.fullmatch(r"[A-Za-z_]\w*(?:\[[^\r\n]+\])?", node) for node in nodes)):
            raise ValueError("Unsupported pytest option or test selection: " + arg)
        name = (PurePosixPath(request["cwd"]) / filename).as_posix()
        if files is not None and not files.get(name):
            raise ValueError("Pytest selection is not an inventoried candidate file: " + name)
        selected.append(arg)
    if not selected or len(selected) > 20 or len(set(selected)) != len(selected):
        raise ValueError("Pytest requires distinct bounded file or node selections")
    return selected


def pytest_inventory(stage, files, *, limit=80):
    """Bounded source-derived selection hints, never collected-case evidence."""
    import hashlib
    from pathlib import PurePosixPath
    rows = []
    for name, digest in sorted(files.items()):
        path = PurePosixPath(name)
        if path.suffix != ".py" or not (path.name.startswith("test_") or path.name.endswith("_test.py")):
            continue
        if path.is_absolute() or ".." in path.parts:
            continue
        source = Path(stage).joinpath(*path.parts)
        if not source.is_file() or source.stat().st_size > 128 * 1024:
            continue
        raw = source.read_bytes()
        if hashlib.sha256(raw).hexdigest() != digest:
            raise ValueError("Candidate test inventory changed")
        try:
            tree = ast.parse(raw)
        except (SyntaxError, ValueError):
            continue
        nodes = []
        for node in tree.body:
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name.startswith("test_"):
                nodes.append(name + "::" + node.name)
            elif isinstance(node, ast.ClassDef) and (node.name.startswith("Test") or node.name.endswith("Test")):
                nodes.extend(name + "::" + node.name + "::" + method.name for method in node.body
                             if isinstance(method, (ast.FunctionDef, ast.AsyncFunctionDef)) and method.name.startswith("test_"))
        rows.append({"file": name, "sha256": digest, "source_nodes": nodes[:30]})
        if len(rows) >= limit:
            break
    return rows


def pytest_report(path):
    if path.stat().st_size > 8 * 1024 * 1024:
        raise ValueError("Pytest report exceeds limit")
    root = ET.parse(path).getroot()
    if root.tag not in ("testsuites", "testsuite"):
        raise ValueError("Invalid pytest result report")
    cases = []
    for case in root.iter("testcase"):
        outcomes = [child for child in case if child.tag in ("failure", "error", "skipped")]
        outcome = outcomes[0].tag if outcomes else "passed"
        if outcome == "skipped" and outcomes[0].get("type") == "pytest.xfail":
            outcome = "xfail"
        cases.append({"file": case.get("file", ""), "class": case.get("classname", ""),
                      "name": case.get("name", ""), "outcome": outcome})
    if not cases or len(cases) > 20000 or any(not c["name"] for c in cases):
        raise ValueError("Pytest report has no bounded test identities")
    return cases


def pytest_node_id(case):
    filename = case["file"].replace("\\", "/")
    module = filename.removesuffix(".py").replace("/", ".")
    classname = case["class"]
    if classname == module:
        return filename + "::" + case["name"]
    if classname.startswith(module + "."):
        return filename + "::" + classname[len(module) + 1:].replace(".", "::") + "::" + case["name"]
    return None


def pytest_outcomes(phases, cases):
    """Join trusted pytest phase reports to JUnit identities, including XPASS."""
    if not isinstance(phases, dict) or len(phases) > 20000:
        raise ValueError("Invalid pytest phase evidence")
    result = []
    for case in cases:
        node = pytest_node_id(case)
        reports = phases.get(node, []) if node else []
        if not isinstance(reports, list):
            result.append({"node_id": node, "outcome": "unknown"})
            continue
        # Pytest can report several calls for unittest subtests under one node.
        # Every subreport must pass, and setup/teardown must each occur once.
        shape = [r.get("phase") for r in reports if isinstance(r, dict)]
        if (len(shape) != len(reports) or len(shape) < 3 or shape[0] != "setup"
                or shape[-1] != "teardown" or any(p != "call" for p in shape[1:-1])
                or any(type(r.get("xfail")) is not bool for r in reports)):
            outcome = "unknown"
        elif any(r["xfail"] for r in reports):
            outcome = "xpass" if any(r["xfail"] and r.get("outcome") == "passed" for r in reports) else "xfail"
        elif all(r.get("outcome") == "passed" for r in reports) and case["outcome"] == "passed":
            outcome = "passed"
        else:
            outcome = case["outcome"] if case["outcome"] != "passed" else "unknown"
        result.append({"node_id": node, "outcome": outcome})
    return result


def pytest_passed(request, worker):
    selected = pytest_selections(request)
    cases = worker.get("pytest_cases") or []
    report = Path(worker.get("pytest_report", ""))
    import hashlib
    if (not report.is_file() or report.parent != Path(worker["log"]).parent
            or report.stat().st_size > 8 * 1024 * 1024
            or hashlib.sha256(report.read_bytes()).hexdigest() != worker.get("pytest_report_sha256")
            or pytest_report(report) != cases):
        return False
    import json
    phase_path = Path(worker.get("pytest_cases_report", ""))
    if (not phase_path.is_file() or phase_path.parent != report.parent
            or phase_path.stat().st_size > 8 * 1024 * 1024
            or hashlib.sha256(phase_path.read_bytes()).hexdigest() != worker.get("pytest_cases_report_sha256")):
        return False
    outcomes = pytest_outcomes(json.loads(phase_path.read_text(encoding="utf-8")), cases)
    if outcomes != worker.get("pytest_test_outcomes") or any(r["outcome"] != "passed" for r in outcomes):
        return False
    def covers(selection, case):
        node = pytest_node_id(case)
        return bool(node and (node == selection or node.startswith(selection + "::")
                              or node.startswith(selection + "[")))
    return bool(cases and all(c["outcome"] == "passed" for c in cases)
                and all(any(covers(s, c) for c in cases) for s in selected)
                and all(any(covers(s, c) for s in selected) for c in cases))


def measurement_matches(actual, request, exit_code, worker=None):
    if exit_code != request["exit_code"] or not matches(actual, request):
        return False
    argv = request["argv"]
    if pytest_args(argv) is not None:
        return exit_code == 0 and bool(worker) and pytest_passed(request, worker) and not re.search(r"\b[1-9][0-9]* (?:xpassed|xfailed|skipped|deselected)\b", actual)
    if "-m" in argv and argv[argv.index("-m") + 1:argv.index("-m") + 2] == ["unittest"]:
        import unittest_observation
        args = argv[argv.index("-m") + 2:]
        selected = [arg for arg in args if arg != "-v"]
        if not selected or any(not all(p.isidentifier() for p in arg.split(".")) for arg in selected):
            return False
        try:
            result = unittest_observation.parse(actual, exit_code)
        except ValueError:
            return False
        if result["failed"] or any(not any(test == name or test.startswith(name + ".")
                                          for test in result["tests"]) for name in selected):
            return False
    return True


def validate(request, allowed):
    fields = {"requirement_id", "argv", "cwd", "exit_code", "operator", "expected", "rationale"}
    if (not isinstance(request, dict) or set(request) - {"fresh_execution", "failure_reproduction"} != fields
            or type(request.get("fresh_execution", False)) is not bool
            or type(request.get("failure_reproduction", False)) is not bool or request["requirement_id"] not in allowed
            or not isinstance(request["argv"], list) or not 2 <= len(request["argv"]) <= 32
            or any(not isinstance(x, str) or not x or len(x) > 8192 or "\0" in x for x in request["argv"])
            or type(request["exit_code"]) is not int or request["operator"] not in ("equal", "contains")
            or not isinstance(request["expected"], str) or not request["expected"].strip() or len(request["expected"]) > 8192
            or not isinstance(request["rationale"], str) or len(request["rationale"].strip()) < 20):
        raise ValueError("Invalid independently selected local observation")
    from project_scope import canonical_scope
    canonical_scope([request["cwd"]])
    if Path(request["argv"][0]).name.lower() in ("cmd.exe", "powershell.exe", "pwsh.exe", "bash.exe"):
        raise ValueError("Use a pinned product executable or interpreter without a command shell")
    return request


def measurement_key(request):
    """Only exact pinned pytest measurements are eligible for current-run sharing."""
    argv = request["argv"]
    if request.get("fresh_execution") or pytest_args(argv) is None or not Path(argv[0]).is_absolute():
        return None
    return tuple(argv), request["cwd"], request["exit_code"], request["operator"], request["expected"]


def _validate_invocation(argv, candidates):
    if len(argv) > 1 and not argv[1].startswith("-"):
        candidates.append(argv[1])
    if Path(argv[0]).name.lower() in ("python", "python.exe", "python3", "python3.exe"):
        position = 1
        while position < len(argv) and argv[position] in ("-B", "-u", "-s", "-E", "-I", "-S", "-P"):
            position += 1
        if position < len(argv) and not argv[position].startswith("-"):
            candidates.append(argv[position])


def _allowed_name(name, names):
    return name in names or (name != "." and any(p.startswith(name.rstrip("/") + "/") for p in names))


def _collect_module(parts, identity, modules):
    if all(part.isidentifier() for part in parts) and identity != "discover":
        modules.update(".".join(parts[:i]) for i in range(1, len(parts) + 1))


def _record_import(node, imported):
    if isinstance(node, ast.Import):
        imported.update({a.asname or a.name.split(".")[0]: a.name for a in node.names})
    elif isinstance(node, ast.ImportFrom) and node.module:
        imported.update({a.asname or a.name: node.module for a in node.names})


def _inspect_assignment(statement, suites, suite_sources, value):
    if isinstance(statement, (ast.Assign, ast.AnnAssign)):
        targets = statement.targets if isinstance(statement, ast.Assign) else [statement.target]
        for target in targets:
            if isinstance(target, ast.Name):
                suites[target.id] = suite_sources(value)


def _read_options(options, node):
    options.update({kw.arg: kw.value for kw in node.keywords if kw.arg in ("start_dir", "pattern")})


def _invalid_start(start, pattern):
    return not (
        isinstance(start, ast.Constant)
        and isinstance(start.value, str)
        and isinstance(pattern, ast.Constant)
        and isinstance(pattern.value, str)
    )


def _invalid_directory(directory, pattern):
    return directory.is_absolute() or ".." in directory.parts or "/" in pattern.value or "\\" in pattern.value


def _has_matching_files(PurePosixPath, directory, fnmatchcase, pattern, names):
    return any(
        (
            PurePosixPath(name).parent == directory
            and fnmatchcase(PurePosixPath(name).name, pattern.value)
            and name.endswith(".py")
        )
        for name in names
    )


def _verify_modules(modules, names, cwd):
    for module in modules:
        if not isinstance(module, str) or not all(part.isidentifier() for part in module.split(".")):
            continue
        path = module.replace(".", "/")
        if any(
            (base / (path + ".py")).as_posix() in names or (base / path / "__init__.py").as_posix() in names
            for base in (cwd, cwd / "src")
        ):
            return
    raise ValueError("Independent observation must reference actual candidate code or tests")


def validate_entrypoint(request, files):
    """Require a candidate entry point, test path or imported candidate module."""
    from pathlib import PurePosixPath
    cwd = PurePosixPath(request["cwd"])
    names = set(files)
    argv = request["argv"]
    if pytest_selections(request, files) is not None:
        return
    modules = set()
    # A trailing filename is not proof that the command executes it. Admit
    # script entry points only in the executable or script position.
    candidates = [argv[0]]
    _validate_invocation(argv, candidates)
    for arg in candidates:
        name = (cwd / arg.replace("\\", "/")).as_posix()
        if _allowed_name(name, names):
            return
    if "-m" in argv:
        try:
            module_index = argv.index("-m") + 1
            module = argv[module_index]
            modules.add(module)
            if module == "unittest":
                for identity in argv[module_index + 1:]:
                    parts = identity.split(".")
                    _collect_module(parts, identity, modules)
        except IndexError as exc:
            raise ValueError("Missing candidate module") from exc

    def inspect_call(value, suites, suite_sources, unittest_runner, executed):
        nonlocal name
        if isinstance(value, ast.Call) and isinstance(value.func, ast.Attribute):
            if value.func.attr == "addTests" and isinstance(value.func.value, ast.Name):
                name = value.func.value.id
                suites[name] = suites.get(name, set()) | (
                    suite_sources(value.args[0]) if value.args else set()
                )
            if value.func.attr == "run" and unittest_runner(value.func.value) and value.args:
                executed.update(suite_sources(value.args[0]))

    if "-c" in argv and Path(argv[0]).name.lower().startswith("python"):
        try:
            code = ast.parse(argv[argv.index("-c") + 1])
        except (IndexError, SyntaxError) as exc:
            raise ValueError("Invalid candidate observation code") from exc
        imported = {}
        for node in ast.walk(code):
            _record_import(node, imported)
        def call_root(node):
            while isinstance(node, ast.Attribute):
                node = node.value
            return node.id if isinstance(node, ast.Name) else None
        modules.update(imported[root] for node in ast.walk(code) if isinstance(node, ast.Call)
                       and (root := call_root(node.func)) in imported)
        # Literal unittest loader calls also execute inventoried tests. Resolve
        # their selectors only when the loaded suite reaches a test runner.
        from fnmatch import fnmatchcase
        suites, loaders, executed = {}, {}, set()
        def unittest_loader(node):
            return (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
                    and isinstance(node.func.value, ast.Attribute)
                    and node.func.value.attr == "defaultTestLoader"
                    and isinstance(node.func.value.value, ast.Name)
                    and imported.get(node.func.value.value.id) == "unittest"
                    and node.func.attr in ("discover", "loadTestsFromName"))
        def suite_sources(node):
            if unittest_loader(node):
                loaders[id(node)] = node
                return {id(node)}
            if isinstance(node, ast.Name):
                return suites.get(node.id, set())
            return set()
        def unittest_runner(node):
            return (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
                    and node.func.attr == "TextTestRunner" and isinstance(node.func.value, ast.Name)
                    and imported.get(node.func.value.id) == "unittest")
        for statement in code.body:
            value = getattr(statement, "value", None)
            inspect_call(value, suites, suite_sources, unittest_runner, executed)
            _inspect_assignment(statement, suites, suite_sources, value)
        # Only validated loader calls can enter a suite. Inspect those that
        # actually reached a runner without traversing and validating them again.
        for identity in executed:
            node = loaders[identity]
            if node.func.attr == "discover":
                options = dict(zip(("start_dir", "pattern"), node.args[:2]))
                _read_options(options, node)
                start = options.get("start_dir", ast.Constant("."))
                pattern = options.get("pattern", ast.Constant("test*.py"))
                if _invalid_start(start, pattern):
                    continue
                directory = cwd / start.value
                if _invalid_directory(directory, pattern):
                    continue
                if _has_matching_files(PurePosixPath, directory, fnmatchcase, pattern, names):
                    return
            if node.func.attr == "loadTestsFromName" and node.args:
                selector = node.args[0]
                if not isinstance(selector, ast.Constant) or not isinstance(selector.value, str):
                    continue
                parts = selector.value.split(".")
                if not all(part.isidentifier() for part in parts):
                    continue
                for length in range(1, len(parts) + 1):
                    module_path = "/".join(parts[:length]) + ".py"
                    if any((base / module_path).as_posix() in names for base in (cwd, cwd / "tests", cwd / "src")):
                        return
    return _verify_modules(modules, names, cwd)


def retained_summary(a, state, root, cycle, name, hash_key):
    link = cycle / "staged-reuse.json"
    if not link.is_file():
        return None
    previous = root / "runs" / a.load_json(link)["previous_cycle"]
    if previous.resolve().parent != (root / "runs").resolve() or previous.name >= cycle.name:
        return None
    rejection = next((r for r in reversed(state.get("rejections", [])) if r["cycle_id"] == previous.name), {})
    path = previous / "evidence" / name
    try:
        if a.sha_file(path) == rejection.get(hash_key):
            return path, a.load_json(path)
    except (OSError, ValueError):
        pass
    return None


def selected_pytest_case(request, worker, actual):
    """Admit one explicit case as proof of the scoped pytest success assertion."""
    command = worker.get("command") or []
    executed = worker.get("executed_command") or []
    if (not command or not executed or request["cwd"] != "." or request["exit_code"] != 0
            or request["operator"] != "contains" or request["expected"] != "1 passed"
            or not Path(request["argv"][0]).is_absolute()
            or Path(request["argv"][0]).resolve() != Path(executed[0]).resolve()):
        return None
    try:
        if command[1:command.index("-m")] != request["argv"][1:request["argv"].index("-m")]:
            return None
        requested = pytest_selections(request)
        aggregate = {"argv": command, "cwd": request["cwd"]}
        selections = pytest_selections(aggregate)
        if (not requested or len(requested) != 1 or requested[0].count("::") < 1
                or not selections or not pytest_passed(aggregate, worker)
                or re.search(r"\b[1-9][0-9]* (?:xpassed|xfailed|skipped|deselected)\b", actual)):
            return None
        node = requested[0]
        cases = [case for case in worker["pytest_cases"] if pytest_node_id(case) == node]
        if len(cases) != 1 or cases[0]["outcome"] != "passed":
            return None
        return node
    except (ValueError, KeyError, IndexError, TypeError):
        return None


def bound_fields(record, expected):
    """Compare the complete set of required receipt fields in one projection."""
    return {key: record.get(key) for key in expected} == expected


def worker_binding(worker, candidate, command, plan_hash):
    return worker.get("worker_released") is True and bound_fields(worker, {
        "candidate": candidate, "command": command, "plan_sha256": plan_hash})


def clean_execution(worker):
    return not (worker.get("collection_error") or worker.get("integrity_error"))


def worker_output(a, worker, evidence):
    log = Path(worker["log"]).resolve()
    if log.parent != evidence or log.stat().st_size > 1024 * 1024 or a.sha_file(log) != worker.get("log_sha256"):
        raise ValueError("Independent local observation log differs or exceeds limit")
    return log, log.read_text(encoding="utf-8", errors="replace").strip()


def measured_candidates(a, cfg, cycle, candidate, configuration):
    """Verify possible structured pytest origins once for this observation batch."""
    import codex_access
    from project_commands import working_directories
    candidates = []
    directories = working_directories(cfg)
    for group in ("test_commands", "validation_commands"):
        commands = cfg.get(group, [])
        if not any(pytest_args(command) is not None for command in commands):
            continue
        summary = cycle / "evidence" / (group + ".json")
        if not summary.is_file():
            continue
        codex_access.project_check_evidence(summary, cycle)
        plan_path = summary.parent / "project-qa-plan.json"
        plan = a.load_json(plan_path)
        plan_hash = a.sha_file(plan_path)
        if plan.get("candidate") != candidate or plan.get("configuration_sha256") != configuration:
            continue
        summary_hash = a.sha_file(summary)
        for row in a.load_json(summary)["results"]:
            index = row.get("check_index")
            if (type(index) is not int or row.get("reused_from")
                    or not 0 <= index < len(commands) or pytest_args(commands[index]) is None
                    or row.get("project_command") != commands[index]
                    or row.get("exit_code") != 0 or row.get("worker_error") or row.get("collection_error")):
                continue
            worker_path = Path(row["worker_record"])
            if a.sha_file(worker_path) != row.get("worker_record_sha256"):
                continue
            worker = a.load_json(worker_path)
            if (not worker_binding(worker, candidate, row["project_command"], plan_hash)
                    or worker.get("command_working_directory") != directories[group][index]
                    or not clean_execution(worker) or not worker.get("pytest_cases")):
                continue
            try:
                _, actual = worker_output(a, worker, summary.parent)
            except (OSError, ValueError, KeyError):
                continue
            reference = {"summary": str(summary), "sha256": summary_hash, "index": index,
                         "worker_record": str(worker_path)}
            candidates.append((worker, actual, reference))
    return candidates


def measured_command(a, cfg, cycle, candidate, request, *, candidates=None):
    """Find an independently executed identical command with a structured passing result."""
    if pytest_args(request["argv"]) is None or request.get("fresh_execution"):
        return None
    if candidates is None:
        import project_runner
        candidates = measured_candidates(a, cfg, cycle, candidate, project_runner.check_configuration(cfg))
    for worker, actual, reference in candidates:
        if worker.get("command_working_directory") != request["cwd"]:
            continue
        same = worker["command"] == request["argv"] and measurement_matches(actual, request, worker["exit_code"], worker)
        case = selected_pytest_case(request, worker, actual) if worker.get("exit_code") == 0 else None
        if same or case:
            return dict(reference, **({"case": case} if case and not same else {}))
    return None


def harness_failure(actual, files):
    """A direct probe exception outside candidate code is inconclusive."""
    if "Traceback (most recent call last):" not in actual:
        return False
    first = actual.split("During handling of the above exception", 1)[0]
    first = first.split("The above exception was the direct cause", 1)[0]
    frames = re.findall(r'File "([^"]+)", line \d+', first)
    if not frames or "<string>" not in frames:
        return False
    for frame in frames:
        normalized = frame.replace("\\", "/")
        if "/project/" in normalized and any(normalized.endswith("/" + name) for name in files):
            return False
    return bool(re.search(r"(?m)^(?:KeyError|TypeError|NameError|AttributeError|IndexError|"
                          r"ImportError|ModuleNotFoundError|SyntaxError|ValueError|PermissionError|FileNotFoundError)\b", first))


def _validation_record(decision):
    return (decision.get("validation") or {}).get("local_verification") or {}


def _check_requests(requests):
    if len(requests) > 50 or len({r.get("requirement_id") for r in requests}) != len(requests):
        raise ValueError("Local observation budget exceeded or duplicate requirement")


def _needs_pytest(candidates, request):
    return (
        candidates is None and pytest_args(request["argv"]) is not None and not request.get("fresh_execution")
    )


def _prior_result(document, request):
    return next((r for r in document["rows"] if r["request"] == request and r["passed"]), None)


def _classify_observation(verdict, worker, request, actual, target):
    status = (
        "passed"
        if verdict
        else "collection_unavailable"
        if worker.get("collection_error")
        else "assertion_mismatch"
    )
    if not verdict and "-c" in request["argv"] and harness_failure(actual, target["files"]):
        status = "harness_error"
    if (
        not verdict
        and pytest_args(request["argv"]) is not None
        and worker.get("exit_code") == 0
        and not worker.get("collection_error")
    ):
        status = "insufficient_execution"
    return status


def observe(a, cfg, state, root, cycle, base, target, task, requests, allowed, stop, *, start_index=0, summary_name="local-verification.json"):
    import project_runner
    from isolated_worker import pending
    evidence = cycle / "evidence"
    candidate = a.identity(target)
    rows = []
    summary = evidence / summary_name
    configuration = project_runner.check_configuration(cfg)
    retained = retained_summary(a, state, root, cycle, "local-verification.json", "local_verification_sha256")
    if not retained:
        from execution_reuse import accepted_origin
        origin = accepted_origin(a, cfg, root, state, candidate, task)
        if origin:
            prior, decision, _ = origin
            ref = _validation_record(decision)
            path = prior / "evidence/local-verification.json"
            if str(path) == ref.get("path") and a.sha_file(path) == ref.get("sha256"):
                retained = path, a.load_json(path)
    _check_requests(requests)
    shared = {}
    candidates = None

    def check_execution(execution, path, pending, plan, plan_sha):
        if execution["exit_code"] or not path.is_file() or pending(cycle) or a.sha_file(plan) != plan_sha:
            raise RuntimeError("Independent local observation worker failed")

    for number, request in enumerate(requests, start_index):
        validate(request, allowed)
        validate_entrypoint(request, target["files"])
        if _needs_pytest(candidates, request):
            candidates = measured_candidates(a, cfg, cycle, candidate, configuration)
        measured = measured_command(a, cfg, cycle, candidate, request, candidates=candidates)
        if measured:
            worker_path = Path(measured["worker_record"])
            worker = a.load_json(worker_path)
            plan = evidence / ("local-observation-" + str(number) + "-plan.json")
            a.write_json(plan, {"candidate": candidate, "task_id": task["id"],
                                "configuration_sha256": configuration, "files": target["files"],
                                "commands": {"local-observation-" + str(number): request["argv"]},
                                "observation": request, "measured_command": measured})
            rows.append({"status": "passed", "requirement_id": request["requirement_id"], "request": request,
                         "passed": True, "measured_command": measured,
                         "plan": str(plan), "plan_sha256": a.sha_file(plan),
                         "worker_record": str(worker_path), "worker_record_sha256": a.sha_file(worker_path),
                         "log": worker["log"], "log_sha256": worker["log_sha256"],
                         **{k: worker[k] for k in ("pytest_report", "pytest_report_sha256") if k in worker}})
            a.write_json(summary, {"candidate": candidate, "rows": rows})
            continue
        if not request.get("fresh_execution") and retained and retained[1].get("candidate") == candidate:
            path, document = retained
            prior_row = _prior_result(document, request)
            if prior_row:
                try:
                    verify_row(a, prior_row, path.parent.parent, candidate, allowed, configuration)
                except (OSError, ValueError, KeyError, TypeError):
                    pass
                else:
                    rows.append(dict(prior_row, reused_from={"path": str(path), "sha256": a.sha_file(path)}))
                    a.write_json(summary, {"candidate": candidate, "rows": rows})
                    continue
        stem = "local-observation-" + str(number)
        plan = evidence / (stem + "-plan.json")
        key = None if cfg.get("check_artifacts") else measurement_key(request)
        if key in shared:
            source = shared[key]
            origin = {"plan": source["plan"], "sha256": source["plan_sha256"], "requirement_id": source["requirement_id"]}
            a.write_json(plan, {"candidate": candidate, "task_id": task["id"], "configuration_sha256": configuration,
                                "files": target["files"], "commands": {stem: request["argv"]},
                                "observation": request, "shared_observation": origin})
            row = dict(source, requirement_id=request["requirement_id"], request=request,
                       plan=str(plan), plan_sha256=a.sha_file(plan), shared_observation=origin)
            verify_row(a, row, cycle, candidate, allowed, configuration)
            rows.append(row)
            a.write_json(summary, {"candidate": candidate, "rows": rows})
            continue
        a.write_json(plan, {"candidate": candidate, "task_id": task["id"], "configuration_sha256": configuration,
                            "files": target["files"], "commands": {stem: request["argv"]},
                            "observation": request, "check_artifacts": __import__("check_artifacts").declarations(cfg)})
        plan_sha = a.sha_file(plan)
        # One total allowance includes preparation, execution and worker teardown.
        budget = a.check_budget(cfg, state, __import__("governance").operation_seconds(cfg, "test"))
        cleanup_reserve = min(60, budget * 0.25)
        command = [sys.executable, "-I", "-B", str(Path(project_runner.__file__)), "--config", cfg["_config_path"],
                   "--observation", stem, "--timeout", str(budget - cleanup_reserve)]
        execution = a.command(cfg, command, cycle / "stage", evidence, stem,
                              a.base_env(cfg, cycle, cycle / "stage", target, base, task), stop,
                              timeout=budget)
        path = evidence / (stem + ".worker.json")
        check_execution(execution, path, pending, plan, plan_sha)
        worker = a.load_json(path)
        if not worker_binding(worker, candidate, request["argv"], plan_sha):
            raise ValueError("Independent local observation worker binding differs")
        log, actual = worker_output(a, worker, evidence)
        verdict = clean_execution(worker) and measurement_matches(actual, request, worker["exit_code"], worker)
        status = _classify_observation(verdict, worker, request, actual, target)
        rows.append({"status": status, "requirement_id": request["requirement_id"], "request": request,
                     "plan": str(plan), "plan_sha256": plan_sha, "worker_record": str(path),
                     "worker_record_sha256": a.sha_file(path), "log": str(log), "log_sha256": worker["log_sha256"],
                     "actual": actual[:8192], "exit_code": worker["exit_code"], "passed": verdict,
                     "collection_error": bool(worker.get("collection_error")),
                     "integrity_error": worker.get("integrity_error"),
                     "command_exit_code": worker.get("command_exit_code", worker["exit_code"]),
                     **{k: worker[k] for k in ("pytest_report", "pytest_report_sha256") if k in worker}})
        if key is not None and verdict:
            shared[key] = rows[-1]
        a.write_json(summary, {"candidate": candidate, "rows": rows})
    return {"path": str(summary), "sha256": a.sha_file(summary), "results": []}, rows


def _validate_requirement(row, request):
    if row["requirement_id"] != request["requirement_id"] or not row["passed"]:
        raise ValueError("Missing passing independent local observation")
    if request.get("fresh_execution") and any(
        k in row for k in ("reused_from", "measured_command", "shared_observation")
    ):
        raise ValueError("Independent criterion requires a separate fresh execution")


def _verify_candidate(data, candidate, request, row):
    if data.get("candidate") != candidate:
        raise ValueError("Retained observation candidate differs")
    original = next((r for r in data["rows"] if r["request"] == request), None)
    if original is None or {k: v for k, v in original.items() if k != "reused_from"} != {
        k: v for k, v in row.items() if k != "reused_from"
    }:
        raise ValueError("Retained observation differs")
    return original


def verify_row(a, row, cycle, candidate, allowed, configuration=None):
    request = validate(row["request"], allowed)
    _validate_requirement(row, request)
    if "reused_from" in row:
        ref = row["reused_from"]
        path = Path(ref["path"]).resolve(strict=True)
        prior = path.parent.parent
        if (prior.parent != cycle.parent or prior.name >= cycle.name
                or path != prior / "evidence/local-verification.json" or a.sha_file(path) != ref["sha256"]):
            raise ValueError("Invalid retained local observation origin")
        data = a.load_json(path)
        original = _verify_candidate(data, candidate, request, row)
        verify_row(a, original, prior, candidate, allowed, configuration)
        return
    if "shared_observation" in row:
        verify_shared_observation(a, row, cycle, candidate, allowed, configuration)
        return

    def extract_result(matches_row, plan, observation, request, ref):
        if (
            len(matches_row) != 1
            or matches_row[0].get("reused_from")
            or plan.get("candidate") != candidate
            or (configuration is not None and plan.get("configuration_sha256") != configuration)
            or not bound_fields(
                observation,
                {
                    "candidate": candidate,
                    "observation": request,
                    "configuration_sha256": plan.get("configuration_sha256"),
                    "files": plan.get("files"),
                    "measured_command": ref,
                },
            )
        ):
            raise ValueError("Measured command binding changed")
        result = matches_row[0]
        if (
            result.get("worker_record") != row["worker_record"]
            or result.get("worker_record_sha256") != row.get("worker_record_sha256")
            or a.sha_file(Path(result["worker_record"])) != row.get("worker_record_sha256")
        ):
            raise ValueError("Measured command worker changed")
        return result

    def verify_assertion():
        assertion_ok = (
            selected_pytest_case(request, worker, actual) == case
            if case
            else result.get("project_command") == request["argv"]
            and measurement_matches(actual, request, worker["exit_code"], worker)
        )
        if (
            not worker_binding(worker, candidate, result.get("project_command"), a.sha_file(plan_path))
            or row.get("log") != str(log)
            or row.get("log_sha256") != worker.get("log_sha256")
            or worker.get("command_working_directory") != request["cwd"]
            or worker.get("exit_code") != 0
            or not clean_execution(worker)
            or not assertion_ok
        ):
            raise ValueError("Measured command assertion changed")

    if "measured_command" in row:
        import codex_access
        ref = row["measured_command"]
        summary = Path(ref["summary"]).resolve()
        if (summary.parent != cycle / "evidence" or summary.name not in ("test_commands.json", "validation_commands.json")
                or a.sha_file(summary) != ref["sha256"]):
            raise ValueError("Measured command origin changed")
        codex_access.project_check_evidence(summary, cycle)
        plan_path = summary.parent / "project-qa-plan.json"
        plan = a.load_json(plan_path)
        observation_plan = Path(row["plan"]).resolve()
        if (observation_plan.parent != summary.parent
                or not re.fullmatch(r"local-observation-\d+-plan\.json", observation_plan.name)
                or a.sha_file(observation_plan) != row["plan_sha256"]):
            raise ValueError("Measured observation plan changed")
        observation = a.load_json(observation_plan)
        matches_row = [r for r in a.load_json(summary)["results"] if r.get("check_index") == ref["index"]]
        result = extract_result(matches_row, plan, observation, request, ref)
        worker = a.load_json(Path(result["worker_record"]))
        log, actual = worker_output(a, worker, summary.parent)
        case = ref.get("case")
        verify_assertion()
        return
    path = cycle / "evidence/local-verification.json"
    plan, worker_path, log = (Path(row[k]).resolve() for k in ("plan", "worker_record", "log"))
    if any(p.parent != path.parent for p in (plan, worker_path, log)) or any(
            a.sha_file(p) != row[k] for p, k in ((plan, "plan_sha256"), (worker_path, "worker_record_sha256"))):
        raise ValueError("Independent local observation changed")
    worker = a.load_json(worker_path)
    plan_data = a.load_json(plan)
    validate_entrypoint(request, plan_data["files"])
    observed_log, actual = worker_output(a, worker, path.parent)

    def invalid_worker():
        return (
            not worker_binding(worker, candidate, request["argv"], row["plan_sha256"])
            or not clean_execution(worker)
            or worker.get("log_sha256") != row["log_sha256"]
            or observed_log != log
            or not bound_fields(plan_data, {"observation": request, "candidate": candidate})
            or (configuration is not None and plan_data.get("configuration_sha256") != configuration)
            or any(row.get(k) != worker.get(k) for k in ("pytest_report", "pytest_report_sha256"))
            or not measurement_matches(actual, request, worker.get("exit_code"), worker)
        )

    if (invalid_worker()):
        raise ValueError("Independent local observation failed its recorded assertion")


def verify_shared_observation(a, row, cycle, candidate, allowed, configuration):
    """Establish a separate criterion binding to one actual measured test run."""
    evidence = cycle / "evidence"
    ref = row["shared_observation"]
    plan = Path(row["plan"]).resolve()
    source = Path(ref["plan"]).resolve()
    destination_stem = re.fullmatch(r"(local-observation-(\d+))-plan\.json", plan.name)
    source_stem = re.fullmatch(r"(local-observation-(\d+))-plan\.json", source.name)
    if (plan.parent != evidence or source.parent != evidence or not destination_stem or not source_stem
            or int(source_stem[2]) >= int(destination_stem[2]) or a.sha_file(plan) != row["plan_sha256"]
            or a.sha_file(source) != ref["sha256"]):
        raise ValueError("Shared measurement plan changed")
    observation = a.load_json(plan)
    original = a.load_json(source)
    request = row["request"]
    prior_request = validate(original["observation"], allowed)
    key = measurement_key(request)
    if (key is None or measurement_key(prior_request) != key or prior_request["requirement_id"] != ref["requirement_id"]
            or prior_request["requirement_id"] == request["requirement_id"]
            or any(k in original for k in ("shared_observation", "measured_command"))
            or original.get("check_artifacts") or not bound_fields(observation, {
                "shared_observation": ref, "observation": request, "candidate": candidate,
                "configuration_sha256": original.get("configuration_sha256"), "task_id": original.get("task_id"),
                "files": original["files"], "commands": {destination_stem[1]: request["argv"]}})
            or original.get("commands") != {source_stem[1]: prior_request["argv"]}
            or Path(row["worker_record"]) != evidence / (source_stem[1] + ".worker.json")
            or Path(row["log"]) != evidence / (source_stem[1] + ".worker.log")):
        raise ValueError("Shared measurement inputs differ")
    worker = a.load_json(Path(row["worker_record"]))
    executed = worker.get("executed_command") or []
    if (not executed or Path(executed[0]).resolve() != Path(request["argv"][0]).resolve()
            or worker.get("command_working_directory") != request["cwd"]):
        raise ValueError("Shared measurement interpreter or directory differs")
    source_row = {key: value for key, value in row.items() if key != "shared_observation"}
    source_row.update(request=prior_request, requirement_id=prior_request["requirement_id"],
                      plan=str(source), plan_sha256=ref["sha256"])
    verify_row(a, source_row, cycle, candidate, allowed, configuration)


def verify(a, ref, cycle, candidate, allowed, configuration=None):
    path = Path(ref["path"]).resolve()
    if path != cycle / "evidence/local-verification.json" or a.sha_file(path) != ref["sha256"]:
        raise ValueError("Local observation summary changed")
    data = a.load_json(path)
    if data.get("candidate") != candidate:
        raise ValueError("Local observation candidate differs")
    result = {}
    for row in data["rows"]:
        rid = row["request"]["requirement_id"]
        if rid in result:
            raise ValueError("Duplicate independent local observation")
        verify_row(a, row, cycle, candidate, allowed, configuration)
        result[rid] = row
    return result
