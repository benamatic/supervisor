"""Verify a narrowly reproduced candidate failure before admitting linked repair."""
from pathlib import Path
import failure_probe
import local_observation as local
from project_scope import canonical_scope, within


def _missing_execution(request, row, passed):
    return (
        not request.get("fresh_execution")
        or not request.get("failure_reproduction")
        or request["cwd"] != "."
        or "-c" not in request["argv"]
        or row["requirement_id"] != request["requirement_id"]
        or row.get("passed") is not passed
        or row.get("status") != ("passed" if passed else "assertion_mismatch")
        or any(key in row for key in ("reused_from", "shared_observation", "measured_command"))
    )


def verify_probe(a, row, cycle, candidate, files, required, configuration, scope, *, passed=False):
    """Authenticate a fresh direct worker, its exact plan and its actual output."""
    evidence = cycle / "evidence"
    request = local.validate(row["request"], required)
    local.validate_entrypoint(request, files)
    failure_probe.validate_program(request["argv"], files)
    if (_missing_execution(request, row, passed)):
        raise ValueError("Candidate reproduction is not a fresh direct probe")
    paths = {k: Path(row[k]).resolve() for k in ("plan", "worker_record", "log")}
    if (any(p.parent != evidence for p in paths.values()) or any(
            a.sha_file(p) != row[k + "_sha256"] for k, p in paths.items())):
        raise ValueError("Candidate reproduction artifacts changed")
    plan = a.load_json(paths["plan"])
    worker = a.load_json(paths["worker_record"])
    log, output = local.worker_output(a, worker, evidence)
    if (log != paths["log"] or not local.worker_binding(worker, candidate, request["argv"], row["plan_sha256"])
            or not local.clean_execution(worker) or worker.get("exit_code") != row.get("exit_code")
            or not local.bound_fields(plan, {"candidate": candidate, "files": files, "observation": request,
                                              "configuration_sha256": configuration})
            or local.measurement_matches(output, request, worker["exit_code"], worker) is not passed):
        raise ValueError("Candidate reproduction worker binding differs")
    report = failure_probe.read_report(worker, paths["worker_record"], files=files, scope=scope)
    if passed:
        if report.get("status") != "completed" or not report.get("source"):
            raise ValueError("Candidate reproduction did not complete")
        return None
    if not failure_probe.behavioral_report(report) or not worker.get("exit_code"):
        raise ValueError("Failure did not originate in scoped candidate code")
    source, line = report["source"], report["line"]
    path = a.safe_path(cycle / "stage", source)
    if a.sha_file(path) != files[source]:
        raise ValueError("Candidate reproduction source changed")
    lines = path.read_text(encoding="utf-8-sig").splitlines()
    if type(line) is not int or not 1 <= line <= len(lines):
        raise ValueError("Candidate reproduction traceback differs from source")
    return source


def _verify_assessment(assessment, receipt, selection, summary, candidate):
    if (
        assessment.get("evidence_sha256") != receipt["evidence_sha256"]
        or selection.get("evidence_sha256") != receipt["evidence_sha256"]
        or not any(
            {k: f.get(k) for k in ("summary", "scope", "criteria", "requirement_ids")} == receipt["finding"]
            and f.get("basis") == "candidate"
            for f in assessment.get("findings", [])
        )
        or summary.get("candidate") != candidate
        or len(summary.get("rows", [])) != 1
    ):
        raise ValueError("Candidate reproduction review binding differs")


def verify_receipt(a, path, cycle, candidate, files, required, task, finding, cfg):
    """Recheck the exact independent selection and failed execution before reuse."""
    path = Path(path).resolve()
    if path != cycle / "evidence/candidate-failure-reproduction.json":
        raise ValueError("Invalid candidate reproduction receipt path")
    import project_runner
    configuration = project_runner.check_configuration(cfg)
    receipt = a.load_json(path)
    if (receipt.get("candidate") != candidate or receipt.get("task_signature") != a.task_signature(task)
            or receipt.get("configuration") != configuration
            or receipt.get("finding") != {k: finding[k] for k in ("summary", "scope", "criteria", "requirement_ids")}
            or not set(finding["requirement_ids"]) <= set(task.get("requirement_ids", []))
            or not within(canonical_scope(finding["scope"]), canonical_scope(task["scope"]))):
        raise ValueError("Candidate reproduction authority differs")
    for key in ("assessment", "selection", "summary"):
        ref = receipt[key]
        p = Path(ref["path"]).resolve()
        if p.parent != (cycle / "evidence" if key == "summary" else cycle) or a.sha_file(p) != ref["sha256"]:
            raise ValueError("Candidate reproduction receipt artifact changed")
    assessment = a.load_json(Path(receipt["assessment"]["path"]))
    selection = a.load_json(Path(receipt["selection"]["path"]))
    summary = a.load_json(Path(receipt["summary"]["path"]))
    _verify_assessment(assessment, receipt, selection, summary, candidate)
    row = summary["rows"][0]
    selected = selection.get("local_requests", [])
    if (len(selected) != 1 or dict(local.pin_python(selected[0], cfg), fresh_execution=True, failure_reproduction=True) != row["request"]
            or row["requirement_id"] not in finding["requirement_ids"]
            or not any(c["id"] == row["requirement_id"] and c["status"] == "fail"
                       for c in assessment["criteria"])):
        raise ValueError("Candidate reproduction selection differs")
    source = verify_probe(a, row, cycle, candidate, files, required, configuration, finding["scope"])
    if source != receipt.get("source"):
        raise ValueError("Candidate reproduction source differs")
    return receipt, row["request"]


def replay(a, cfg, state, root, cycle, base, target, task, required, configuration, stop):
    """Require the original reproduced behavior to pass on a linked repair."""
    lineage = task["lineage"]
    ref = lineage["failed_probe"]
    parent = root / "runs" / lineage["parent_cycle"]
    path = Path(ref["path"]).resolve()
    inventory = parent / "evidence/lineage-inventory.json"
    if (path != parent / "evidence/candidate-failure-reproduction.json"
            or a.sha_file(path) != ref["sha256"] or a.sha_file(inventory) != lineage["inventory_sha256"]):
        raise ValueError("Linked candidate reproduction changed")
    receipt = a.load_json(path)
    files = a.load_json(inventory)["candidate"]
    if (receipt.get("candidate") != lineage["candidate"] or receipt.get("task_signature") != lineage["parent_signature"]
            or receipt.get("configuration") != configuration
            or not within(canonical_scope(receipt["finding"]["scope"]), canonical_scope(task["scope"]))):
        raise ValueError("Linked candidate reproduction authority differs")
    summary = Path(receipt["summary"]["path"]).resolve()
    if summary.parent != parent / "evidence" or a.sha_file(summary) != receipt["summary"]["sha256"]:
        raise ValueError("Linked candidate reproduction summary changed")
    rows = a.load_json(summary)["rows"]
    if len(rows) != 1:
        raise ValueError("Linked candidate reproduction is ambiguous")
    verify_probe(a, rows[0], parent, lineage["candidate"], files, required, configuration, receipt["finding"]["scope"])
    request = rows[0]["request"]
    ref, fresh = local.observe(a, cfg, state, root, cycle, base, target, task, [request], required, stop,
                               start_index=80, summary_name="local-verification-repair.json")
    if len(fresh) != 1 or not fresh[0].get("passed"):
        raise ValueError("Linked candidate reproduction did not pass")
    verify_probe(a, fresh[0], cycle, a.identity(target), target["files"], required, configuration, task["scope"], passed=True)
    return ref
