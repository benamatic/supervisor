"""Independent, bounded local observations of an exact staged candidate."""
import ast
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
        argv = [str(executable), *argv[1:]]
        if "-m" in argv and argv[argv.index("-m") + 1:argv.index("-m") + 2] == ["unittest"] and "-v" not in argv:
            argv.insert(argv.index("-m") + 2, "-v")
        request = dict(request, argv=argv)
    return request


def measurement_matches(actual, request, exit_code):
    if exit_code != request["exit_code"] or not matches(actual, request):
        return False
    argv = request["argv"]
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
    if (not isinstance(request, dict) or set(request) != fields or request["requirement_id"] not in allowed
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


def validate_entrypoint(request, files):
    """Require a candidate entry point, test path or imported candidate module."""
    from pathlib import PurePosixPath
    cwd = PurePosixPath(request["cwd"])
    names = set(files)
    argv = request["argv"]
    modules = set()
    # A trailing filename is not proof that the command executes it. Admit
    # script entry points only in the executable or script position.
    candidates = [argv[0]]
    if len(argv) > 1 and not argv[1].startswith("-"):
        candidates.append(argv[1])
    if Path(argv[0]).name.lower() in ("python", "python.exe", "python3", "python3.exe"):
        position = 1
        while position < len(argv) and argv[position] in ("-B", "-u", "-s", "-E", "-I", "-S", "-P"):
            position += 1
        if position < len(argv) and not argv[position].startswith("-"):
            candidates.append(argv[position])
    for arg in candidates:
        name = (cwd / arg.replace("\\", "/")).as_posix()
        if name in names or (name != "." and any(p.startswith(name.rstrip("/") + "/") for p in names)):
            return
    if "-m" in argv:
        try:
            module_index = argv.index("-m") + 1
            module = argv[module_index]
            modules.add(module)
            if module == "unittest":
                for identity in argv[module_index + 1:]:
                    parts = identity.split(".")
                    if all(part.isidentifier() for part in parts) and identity != "discover":
                        modules.update(".".join(parts[:i]) for i in range(1, len(parts) + 1))
        except IndexError as exc:
            raise ValueError("Missing candidate module") from exc
    if "-c" in argv and Path(argv[0]).name.lower().startswith("python"):
        try:
            code = ast.parse(argv[argv.index("-c") + 1])
        except (IndexError, SyntaxError) as exc:
            raise ValueError("Invalid candidate observation code") from exc
        imported = {}
        for node in ast.walk(code):
            if isinstance(node, ast.Import):
                imported.update({a.asname or a.name.split(".")[0]: a.name for a in node.names})
            elif isinstance(node, ast.ImportFrom) and node.module:
                imported.update({a.asname or a.name: node.module for a in node.names})
        def call_root(node):
            while isinstance(node, ast.Attribute):
                node = node.value
            return node.id if isinstance(node, ast.Name) else None
        modules.update(imported[root] for node in ast.walk(code) if isinstance(node, ast.Call)
                       and (root := call_root(node.func)) in imported)
    for module in modules:
        if not isinstance(module, str) or not all(part.isidentifier() for part in module.split(".")):
            continue
        path = module.replace(".", "/")
        if any((base / (path + ".py")).as_posix() in names or (base / path / "__init__.py").as_posix() in names
               for base in (cwd, cwd / "src")):
            return
    raise ValueError("Independent observation must reference actual candidate code or tests")


def observe(a, cfg, state, root, cycle, base, target, task, requests, allowed, stop):
    import project_runner
    from isolated_worker import pending
    evidence = cycle / "evidence"
    candidate = a.identity(target)
    rows = []
    if len(requests) > 50 or len({r.get("requirement_id") for r in requests}) != len(requests):
        raise ValueError("Local observation budget exceeded or duplicate requirement")
    for number, request in enumerate(requests):
        validate(request, allowed)
        validate_entrypoint(request, target["files"])
        stem = "local-observation-" + str(number)
        plan = evidence / (stem + "-plan.json")
        a.write_json(plan, {"candidate": candidate, "task_id": task["id"], "configuration_sha256": project_runner.check_configuration(cfg),
                            "files": target["files"], "commands": {stem: request["argv"]},
                            "observation": request, "check_artifacts": __import__("check_artifacts").declarations(cfg)})
        plan_sha = a.sha_file(plan)
        command = [sys.executable, "-I", "-B", str(Path(project_runner.__file__)), "--config", cfg["_config_path"],
                   "--observation", stem, "--timeout", str(min(120, a.check_budget(cfg, state, 1800)))]
        execution = a.command(cfg, command, cycle / "stage", evidence, stem,
                              a.base_env(cfg, cycle, cycle / "stage", target, base, task), stop,
                              timeout=min(150, a.check_budget(cfg, state, 1800)))
        path = evidence / (stem + ".worker.json")
        if execution["exit_code"] or not path.is_file() or pending(cycle) or a.sha_file(plan) != plan_sha:
            raise RuntimeError("Independent local observation worker failed")
        worker = a.load_json(path)
        log = Path(worker["log"])
        if (worker.get("candidate") != candidate or worker.get("command") != request["argv"]
                or worker.get("plan_sha256") != plan_sha or worker.get("worker_released") is not True or worker.get("collection_error")
                or log.parent != evidence or a.sha_file(log) != worker.get("log_sha256")):
            raise ValueError("Independent local observation worker binding differs")
        if log.stat().st_size > 1024 * 1024:
            raise ValueError("Independent local observation output exceeds limit")
        actual = log.read_text(encoding="utf-8", errors="replace").strip()
        verdict = measurement_matches(actual, request, worker["exit_code"])
        rows.append({"requirement_id": request["requirement_id"], "request": request,
                     "plan": str(plan), "plan_sha256": plan_sha, "worker_record": str(path),
                     "worker_record_sha256": a.sha_file(path), "log": str(log), "log_sha256": worker["log_sha256"],
                     "actual": actual[:8192], "exit_code": worker["exit_code"], "passed": verdict})
    path = evidence / "local-verification.json"
    a.write_json(path, {"candidate": candidate, "rows": rows})
    return {"path": str(path), "sha256": a.sha_file(path), "results": []}, rows


def verify(a, ref, cycle, candidate, allowed):
    path = Path(ref["path"]).resolve()
    if path != cycle / "evidence/local-verification.json" or a.sha_file(path) != ref["sha256"]:
        raise ValueError("Local observation summary changed")
    data = a.load_json(path)
    if data.get("candidate") != candidate:
        raise ValueError("Local observation candidate differs")
    result = {}
    for row in data["rows"]:
        request = validate(row["request"], allowed)
        rid = request["requirement_id"]
        if rid in result or row["requirement_id"] != rid or not row["passed"]:
            raise ValueError("Missing passing independent local observation")
        plan, worker_path, log = (Path(row[k]).resolve() for k in ("plan", "worker_record", "log"))
        if any(p.parent != path.parent for p in (plan, worker_path, log)) or any(
                a.sha_file(p) != row[k] for p, k in ((plan, "plan_sha256"), (worker_path, "worker_record_sha256"), (log, "log_sha256"))):
            raise ValueError("Independent local observation changed")
        worker = a.load_json(worker_path)
        plan_data = a.load_json(plan)
        validate_entrypoint(request, plan_data["files"])
        if log.stat().st_size > 1024 * 1024:
            raise ValueError("Independent local observation output exceeds limit")
        actual = log.read_text(encoding="utf-8", errors="replace").strip()
        if (worker.get("candidate") != candidate or worker.get("worker_released") is not True or worker.get("collection_error")
                or worker.get("plan_sha256") != row["plan_sha256"] or worker.get("command") != request["argv"]
                or worker.get("log_sha256") != row["log_sha256"] or Path(worker["log"]).resolve() != log
                or plan_data.get("observation") != request or plan_data.get("candidate") != candidate
                or not measurement_matches(actual, request, worker.get("exit_code"))):
            raise ValueError("Independent local observation failed its recorded assertion")
        result[rid] = row
    return result
