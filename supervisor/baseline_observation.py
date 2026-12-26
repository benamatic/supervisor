"""Candidate-bound, opt-in adoption observations for verbose unittest commands."""
from pathlib import Path
import time
import uuid

import governance as gov
import routed
import unittest_observation as observation


def test_inputs(files):
    return {name: digest for name, digest in files.items()
            if name.endswith(".py") and (Path(name).name.startswith("test_") or
               Path(name).name.endswith("_test.py") or "tests" in Path(name).parts)}


def ensure(a, cfg, state, root, base, stop):
    commands = cfg["test_commands"]
    if not commands or not all(observation.supported(cmd) for cmd in commands):
        raise ValueError("Baseline observation requires verbose unittest commands")
    gate = routed.gate_identity(cfg)
    path = root / "unittest-baseline.json"
    if path.exists():
        record = a.load_json(path)
        verify_evidence(a, record)
        if record["gate"] == gate and record["checkpoint"] == a.identity(base):
            return
    else:
        record = None
        # Existing projects may opt in after delivery. Their first observation
        # must pass completely, since no earlier exception evidence exists.
    cycle = root / "runs" / ("baseline-" + uuid.uuid4().hex)
    a.create_cycle(cycle)
    (cycle / "evidence").mkdir()
    stage = cycle / "stage"
    a.make_stage(cfg, base, stage, cycle, stop)
    task = {"id": "BASELINE"}
    results, _ = a.run_checks(cfg, {"active": {"started_epoch": time.time()}}, root, cycle,
        a.stage_config(cfg, stage, base), base, base, task, stop, "test_commands",
        isolated=True, continue_on_failure=True)
    if a.identity(a.snapshot(cfg)) != a.identity(base) or routed.gate_identity(cfg) != gate:
        raise ValueError("Baseline inputs changed during observation")
    rows = observations(a, commands, results)
    if record is None and state.get("decisions") and any(row["failed"] for row in rows):
        raise ValueError("A new baseline after delivery must pass completely")
    if record:
        # Reconciliation may change the source or gates. Only unchanged commands
        # may retain previously observed failures, and test inputs stay pinned.
        old = {gov.digest(row["command"]): row for row in record["observations"]}
        previous_tests = {test for row in old.values() for test in row["tests"]}
        current_tests = {test for row in rows for test in row["tests"]}
        if not previous_tests <= current_tests:
            raise ValueError("Re-observation removed previously collected tests")
        for row in rows:
            prior = old.get(gov.digest(row["command"]))
            if row["failed"] and (not prior or not observation.permits(prior, row)):
                raise ValueError("Re-observation introduced new failures")
        if any(row["failed"] for row in rows) and any(
                base["files"].get(name) != value for name, value in record.get("test_inputs", {}).items()):
            raise ValueError("Changed test inputs cannot retain baseline exceptions")
        archive(root=path.parent, record=record)
    record = {"version": 1, "gate": gate, "checkpoint": a.identity(base), "observations": rows,
              "test_inputs": test_inputs(base["files"])}
    gov.atomic(path, record)


def archive(root, record):
    path = root / "baseline-history" / (gov.digest(record) + ".json")
    if not path.exists():
        gov.atomic(path, record)


def verify_evidence(a, record):
    for row in record["observations"]:
        path = Path(row["log"])
        if not path.is_file() or a.sha_file(path) != row["sha256"]:
            raise ValueError("Baseline observation evidence changed")


def observations(a, commands, results):
    if len(commands) != len(results):
        raise ValueError("Incomplete unittest observations")
    rows = []
    for command, result in zip(commands, results):
        if result.get("worker_error") or not result.get("worker_log"):
            raise ValueError("Unittest worker failed")
        log = Path(result["worker_log"])
        if a.sha_file(log) != result["worker_log_sha256"]:
            raise ValueError("Unittest output changed")
        parsed = observation.parse(log.read_text(encoding="utf-8", errors="replace"), result["exit_code"])
        rows.append(dict(parsed, command=command, log=str(log), sha256=a.sha_file(log)))
    return rows


def evaluate(a, cfg, root, base, target, results, *, complete):
    record = a.load_json(root / "unittest-baseline.json")
    verify_evidence(a, record)
    if record["checkpoint"] != a.identity(base) or record["gate"] != routed.gate_identity(cfg):
        raise ValueError("Unittest observation does not match the current checkpoint")
    try:
        rows = observations(a, cfg["test_commands"], results)
    except ValueError:
        return None
    old_inputs = record.get("test_inputs", {})
    # Exceptions remain bound to the original test inputs. Fully passing
    # observations may advance to authorized changes under the routed scope gate.
    if any(row["failed"] for row in rows) and any(
            target["files"].get(name) != value for name, value in old_inputs.items()):
        return None
    if any(old["command"] != new["command"] for old, new in zip(record["observations"], rows)):
        return None
    if not all(observation.permits(old, new, complete=complete)
               for old, new in zip(record["observations"], rows)):
        return None
    return rows


def advance(root, checkpoint, rows, files):
    path = root / "unittest-baseline.json"
    import json
    record = json.loads(path.read_text(encoding="utf-8"))
    archive(root, record)
    record.update(checkpoint=checkpoint, observations=rows, test_inputs=test_inputs(files))
    gov.atomic(path, record)


def next_record(record, checkpoint, rows, files):
    """Predict the durable baseline update for promotion recovery."""
    return dict(record, checkpoint=checkpoint, observations=rows, test_inputs=test_inputs(files))



def classify_failure(a, result):
    """Admit only measured test failures from a released, intact worker."""
    worker = Path(result["worker_record"])
    if a.sha_file(worker) != result["worker_record_sha256"]:
        raise ValueError("Baseline worker observation changed")
    measured = a.load_json(worker)
    if measured.get("worker_released") is not True or measured.get("collection_error"):
        return "collection_unavailable"
    log = Path(measured["log"])
    if a.sha_file(log) != measured["log_sha256"]:
        raise ValueError("Baseline log changed")
    if result["exit_code"] != 1 or measured.get("command_exit_code", measured.get("exit_code")) != 1:
        return "command_failed"
    if measured.get("pytest_report"):
        report = Path(measured["pytest_report"])
        if a.sha_file(report) != measured.get("pytest_report_sha256"):
            raise ValueError("Baseline pytest report changed")
        cases = measured.get("pytest_cases", [])
        if any(row.get("outcome") == "error" for row in cases):
            return "collection_unavailable"
        if any(row.get("outcome") == "failure" for row in cases):
            return "product_defect"
        return "command_failed"
    try:
        parsed = observation.parse(log.read_text(encoding="utf-8", errors="replace"), result["exit_code"])
        if parsed["failed"]:
            return "product_defect"
    except ValueError:
        pass
    return "command_failed"


def readiness(a, cfg, root, stop):
    """Measure the exact approved baseline commands without granting exceptions."""
    import project_runner
    import codex_access
    base = a.snapshot(cfg)
    key = gov.digest([a.identity(base), project_runner.check_configuration(cfg)])
    path = root / "baseline-readiness" / (key + ".json")
    if path.is_file():
        prior = a.load_json(path)
        if prior.get("identity") == key and prior.get("status") in ("passed", "product_defects"):
            try:
                for ref in prior["checks"]:
                    summary = Path(ref["path"])
                    if a.sha_file(summary) != ref["sha256"]:
                        raise ValueError("Baseline summary changed")
                    codex_access.project_check_evidence(summary, summary.parent.parent)
                return dict(prior, reused=True)
            except (OSError, ValueError, KeyError):
                pass
    cycle = root / "runs" / ("cycle-000000-" + uuid.uuid4().hex[:8])
    a.create_cycle(cycle)
    (cycle / "evidence").mkdir()
    stage = cycle / "stage"
    gov.atomic(path, {"identity": key, "status": "running", "cycle": cycle.name, "at": gov.utc()})
    started = time.monotonic()
    a.make_stage(cfg, base, stage, cycle, stop)
    rows, refs = [], []
    for group in ("validation_commands", "test_commands"):
        results, _ = a.run_checks(cfg, {"active": {"started_epoch": time.time()}}, root, cycle,
            a.stage_config(cfg, stage, base), base, base, {"id": "READINESS"}, stop, group,
            isolated=True, continue_on_failure=True)
        summary = cycle / "evidence" / (group + ".json")
        refs.append({"path": str(summary), "sha256": a.sha_file(summary)})
        for result in results:
            if result.get("worker_error") or result.get("integrity_error"):
                category = "infrastructure"
            elif result.get("collection_error"):
                category = "collection_unavailable"
            elif result.get("exit_code"):
                category = classify_failure(a, result)
            else:
                category = "passed"
            rows.append({"command": result.get("project_command"), "category": category,
                         "exit_code": result.get("exit_code"), "worker_record": result.get("worker_record"),
                         "seconds": result.get("seconds")})
    if a.identity(a.snapshot(cfg)) != a.identity(base):
        raise ValueError("Baseline candidate changed during readiness")
    categories = {r["category"] for r in rows}
    status = ("no_commands" if not rows else "incomplete" if categories - {"passed", "product_defect"} else
              "product_defects" if "product_defect" in categories else "passed")
    document = {"identity": key, "candidate": a.identity(base), "status": status, "checks": refs,
                "rows": rows, "elapsed_seconds": time.monotonic() - started, "at": gov.utc()}
    gov.atomic(cycle / "baseline-readiness.json", document)
    gov.atomic(path, document)
    return document
