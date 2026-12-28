"""Constrained direct candidate probes with separately captured Python exceptions."""
import ast
import builtins
import inspect
import json
import os
from pathlib import Path
import sys
import traceback
import types


EXPECTED_EXCEPTIONS = {"ValueError", "TypeError", "KeyError", "IndexError", "RuntimeError",
                       "AssertionError", "PermissionError", "FileNotFoundError", "FileExistsError"}


def _validate_statement(statement):
    if len(statement.body) != 1 or len(statement.handlers) != 1 or statement.orelse or statement.finalbody:
        raise ValueError("Failure probe requires one expected exception")
    handler = statement.handlers[0]
    if (
        not isinstance(handler.type, ast.Name)
        or handler.type.id not in EXPECTED_EXCEPTIONS
        or handler.name
        or len(handler.body) != 1
        or not isinstance(handler.body[0], ast.Pass)
    ):
        raise ValueError("Failure probe exception is not supported")
    return statement.body[0]


def _validate_call(expr):
    if (
        not isinstance(expr, ast.Call)
        or not isinstance(expr.func, ast.Name)
        or expr.func.id != "print"
        or len(expr.args) != 1
        or expr.keywords
        or not isinstance(expr.args[0], ast.Constant)
        or not isinstance(expr.args[0].value, str)
        or len(expr.args[0].value) > 256
        or not expr.args[0].value.isalnum()
    ):
        raise ValueError("Failure probe output must be a simple success marker")


def validate_program(argv, files):
    """Accept one inventoried imported callable with literal inputs and optional output."""
    if len(argv) not in (3, 4) or argv[1:-2] not in ([], ["-B"]) or argv[-2] != "-c":
        raise ValueError("Failure probe must be a direct Python call")
    tree = ast.parse(argv[-1])
    body = tree.body
    if (len(body) not in (2, 3) or not isinstance(body[0], ast.ImportFrom)
            or body[0].level or not body[0].module or len(body[0].names) != 1
            or body[0].names[0].asname):
        raise ValueError("Failure probe must import one candidate callable")
    module = body[0].module.replace(".", "/")
    if module + ".py" not in files and module + "/__init__.py" not in files:
        raise ValueError("Failure probe module is outside the candidate")
    name = body[0].names[0].name
    if name in vars(builtins):
        raise ValueError("Failure probe cannot shadow a builtin")
    statement = body[1]
    if isinstance(statement, ast.Try):
        statement = _validate_statement(statement)
    call = statement.value if isinstance(statement, ast.Expr) else None
    if (not isinstance(call, ast.Call) or not isinstance(call.func, ast.Name) or call.func.id != name
            or any(kw.arg is None for kw in call.keywords)):
        raise ValueError("Failure probe must call the imported candidate")

    def literal(node):
        if (isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "bytes"
                and len(node.args) == 1 and not node.keywords and isinstance(node.args[0], ast.Constant)
                and type(node.args[0].value) is int and 0 <= node.args[0].value <= 1024 * 1024):
            return
        ast.literal_eval(node)

    for arg in [*call.args, *(kw.value for kw in call.keywords)]:
        literal(arg)
    if len(body) == 3:
        expr = body[2].value if isinstance(body[2], ast.Expr) else None
        _validate_call(expr)
    return argv[-1]


def main():
    code = sys.argv[1]
    sys.path[:0] = [str(Path.cwd() / "src"), str(Path.cwd())]
    path = Path(os.environ["SUPERVISOR_WORKER_SCRATCH"]) / "supervisor-failure-probe.json"
    # Open before candidate execution so an interrupted probe leaves an invalid report.
    with path.open("x", encoding="utf-8") as stream:
        report = {"status": "completed"}
        try:
            body = ast.parse(code).body
            namespace = {"__name__": "__main__"}
            exec(compile(ast.Module(body=[body[0]], type_ignores=[]), "<supervisor-probe>", "exec"), namespace)
            statement = body[1]
            expects = isinstance(statement, ast.Try)
            call = statement.body[0].value if expects else statement.value
            function = namespace[call.func.id]
            if (not isinstance(function, types.FunctionType) or function.__code__.co_flags &
                    (inspect.CO_GENERATOR | inspect.CO_COROUTINE | inspect.CO_ASYNC_GENERATOR)):
                raise ValueError("Expected a synchronous candidate Python function")
            source = function.__code__
            frame = {"file": source.co_filename, "line": source.co_firstlineno}
            if expects:
                expected = getattr(builtins, statement.handlers[0].type.id)
                try:
                    eval(compile(ast.Expression(call), "<supervisor-probe>", "eval"), namespace)
                except expected:
                    pass
                else:
                    report = {"status": "missing_exception", "exception": expected.__name__, "frames": [frame]}
            else:
                eval(compile(ast.Expression(call), "<supervisor-probe>", "eval"), namespace)
            if report["status"] == "completed":
                report["frames"] = [frame]
                if len(body) == 3:
                    exec(compile(ast.Module(body=[body[2]], type_ignores=[]), "<supervisor-probe>", "exec"), namespace)
        except BaseException as exc:
            frames = [{"file": f.filename, "line": f.lineno} for f in traceback.extract_tb(exc.__traceback__)]
            report = {"status": "exception", "exception": type(exc).__name__, "frames": frames}
            traceback.print_exc()
        json.dump(report, stream, sort_keys=True)
    return int(report["status"] != "completed")


if __name__ == "__main__":
    raise SystemExit(main())


def seal_report(scratch, work, files, candidate, plan_hash, command):
    """Resolve the wrapper's exception frames against the verified candidate inventory."""
    import hashlib
    path = scratch / "supervisor-failure-probe.json"
    if path.is_symlink() or not path.is_file() or path.stat().st_size > 65536:
        raise ValueError("Trusted failure probe report is missing or invalid")
    raw = json.loads(path.read_text(encoding="utf-8"))
    if raw.get("status") not in ("completed", "exception", "missing_exception"):
        raise ValueError("Invalid trusted failure probe result")
    source = line = digest = None
    if raw.get("frames"):
        frames = raw.get("frames") or []
        if not frames:
            raise ValueError("Trusted failure probe has no traceback")
        frame = frames[-1]
        location = Path(frame["file"]).resolve()
        if location.is_relative_to(work.resolve()):
            name = location.relative_to(work.resolve()).as_posix()
            if name in files:
                digest = hashlib.sha256(location.read_bytes()).hexdigest()
                if digest != files[name]:
                    raise ValueError("Failure probe source changed")
                source, line = name, frame["line"]
    return {"status": raw["status"], "exception": raw.get("exception"), "source": source,
            "line": line, "source_sha256": digest, "candidate": candidate,
            "plan_sha256": plan_hash, "command": command}


def read_report(worker, worker_path, *, files=None, scope=None):
    """Read only a host-sealed report bound to its worker and optional inventory."""
    import hashlib
    from project_scope import canonical_scope, within
    ref = worker.get("failure_probe_report") or {}
    path = Path(ref.get("path", "")).resolve()
    expected_name = Path(worker_path).name.replace(".worker.json", ".failure-probe.json")
    if path.parent != Path(worker_path).resolve().parent or path.name != expected_name:
        raise ValueError("Failure probe report path differs")
    raw = path.read_bytes()
    if hashlib.sha256(raw).hexdigest() != ref.get("sha256"):
        raise ValueError("Failure probe report hash differs")
    report = json.loads(raw)
    if any(report.get(k) != worker.get(k) for k in ("candidate", "plan_sha256", "command")):
        raise ValueError("Failure probe report binding differs")
    name = report.get("source")
    if files is not None and name and (name not in files or files[name] != report.get("source_sha256")):
        raise ValueError("Failure probe report source differs")
    if scope is not None and name and not within(canonical_scope([name]), canonical_scope(scope)):
        raise ValueError("Failure probe report exceeds scope")
    return report


def behavioral_report(report):
    if report.get("status") == "missing_exception":
        return bool(report.get("source")) and report.get("exception") in EXPECTED_EXCEPTIONS
    return (report.get("status") == "exception" and bool(report.get("source"))
            and report.get("exception") in {"NameError", "UnboundLocalError", "ImportError", "AttributeError",
                "ValueError", "TypeError", "AssertionError", "KeyError", "IndexError", "RuntimeError"})
