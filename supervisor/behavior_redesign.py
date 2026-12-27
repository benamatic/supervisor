"""Behavior-first design decisions bound to durable, independently observed work."""
from pathlib import Path
import ast
from collections import Counter
import re

import governance as gov
from project_scope import canonical_scope, matches, within


BEHAVIOR_REASONS = ("Deterministic validation failed", "Independent local observation measured an application mismatch",
                    "Independent QA or required checks failed", "Integration routed to FIX-")

RECOVERY_PROTOCOL = 4


def investigation_key(a, task, current, gate, records):
    """Version the reviewed recovery protocol without rewriting old receipts."""
    return gov.digest([RECOVERY_PROTOCOL, a.task_signature(task), a.identity(current), gate, records])


def previous_investigation(a, root, state, task, bound):
    key = state.get("task_blocks", {}).get(task["id"], {}).get("investigation", "")
    if not re.fullmatch(r"[a-f0-9]{64}", key):
        return {}
    path = Path(root) / "behavior-investigations" / (key + ".json")
    if not path.is_file():
        return {}
    record = a.load_json(path)
    if (record.get("sha256") != gov.digest({k: v for k, v in record.items() if k != "sha256"})
            or record.get("binding") != bound or not re.fullmatch(r"cycle-\d+-[a-f0-9]+", record.get("cycle", ""))):
        return {}
    folder = Path(root) / "runs" / record["cycle"]
    result = {}
    for name, digest in record.get("proofs", {}).items():
        if name not in ("design_review.result.json", "design_review.correction.result.json",
                        "synthesize.result.json", "synthesize.correction.result.json"):
            continue
        artifact = folder / name
        if artifact.is_file() and a.sha_file(artifact) == digest:
            result[name] = a.load_json(artifact)
    return result


def previous_review(a, root, state, task, bound):
    """Return advisory review feedback for the same verified assignment."""
    for path in sorted((Path(root) / "reviewed-designs").glob("*.json")):
        record = a.load_json(path)
        old = record.get("binding", {})
        if (record.get("sha256") == gov.digest({k: v for k, v in record.items() if k != "sha256"})
                and {k: v for k, v in old.items() if k != "protocol"} ==
                    {k: v for k, v in bound.items() if k != "protocol"}
                and record.get("review", {}).get("plan_sha256") == gov.digest(record.get("plan"))):
            return {"previous_reviewed_plan": record["plan"], "previous_review": record["review"],
                    "renewal_reason": "Executable file scope must be independently reviewed"}
    for rejection in reversed(state.get("rejections", [])):
        cycle = rejection.get("cycle_id", "")
        if (rejection.get("task_id") != task["id"] or rejection.get("baseline") != bound["base"]["tree_id"]
                or not re.fullmatch(r"cycle-\d+-[a-f0-9]+", cycle)):
            continue
        folder = Path(root) / "runs" / cycle
        if not (folder / "task-contract.json").is_file():
            continue
        contract = a.load_json(folder / "task-contract.json")
        if (contract.get("contract_hash") != gov.digest({k: v for k, v in contract.items() if k != "contract_hash"})
                or contract.get("task_revision") != bound["task"]):
            continue
        return {name: a.load_json(folder / name) for name in
                ("design_review.result.json", "design_review.correction.result.json",
                 "synthesize.correction.result.json") if (folder / name).is_file()}
    return {}


def obsolete_review_scope(a, root, state, task, block):
    """Renew a verified legacy design whose prose scope could never authorize files."""
    if block.get("reason") != "Change outside the authorized task scope":
        return False
    for rejection in reversed(state.get("rejections", [])):
        cycle = rejection.get("cycle_id", "")
        if (rejection.get("task_id") != task["id"] or rejection.get("reason") != block["reason"]
                or not re.fullmatch(r"cycle-\d+-[a-f0-9]+", cycle)):
            continue
        path = Path(root) / "runs" / cycle / "evidence/reviewed-redesign.json"
        if not path.is_file():
            return False
        origin = a.load_json(path).get("origin", {})
        source = Path(origin.get("path") or "")
        if not source.is_file() or a.sha_file(source) != origin.get("sha256"):
            return False
        record = a.load_json(source)
        plan = record.get("plan", {})
        return (record.get("sha256") == gov.digest({k: v for k, v in record.items() if k != "sha256"})
                and plan.get("binding", {}).get("task") == a.task_signature(task)
                and plan.get("binding", {}).get("base", {}).get("tree_id") == block.get("tree_id")
                and record.get("review", {}).get("plan_sha256") == gov.digest(plan)
                and any(isinstance(p, str) and any(c.isspace() for c in p) for p in plan.get("scope", [])))
    return False


def behavioral_output(text, exit_code):
    """Exclude collection, import, and harness failures from architectural escalation."""
    # Cleanup errors can follow a genuine assertion. Classify the first failure.
    text = text.split("During handling of the above exception", 1)[0]
    if re.search(r"\b(?:NameError|ImportError|ModuleNotFoundError|SyntaxError|PermissionError|TimeoutError)\b", text):
        return False
    if exit_code == 0:
        return False  # Missing expected output can be insufficient evidence.
    if "AssertionError" in text:
        return True
    frames = re.findall(r'File "([^"]+)", line \d+', text)
    if not frames:
        return False
    last = frames[-1].replace("\\", "/")
    return "/project/" in last and "/tests/" not in last and "/test_" not in last


def worker_behavior(a, path, expected_hash):
    if a.sha_file(path) != expected_hash:
        return False
    worker = a.load_json(path)
    log = Path(worker["log"])
    if (not worker.get("worker_released") or worker.get("collection_error") or worker.get("integrity_error")
            or a.sha_file(log) != worker.get("log_sha256")):
        return False
    if worker.get("failure_probe_report"):
        import failure_probe
        try:
            plan_path = Path(path).with_name(Path(path).name.replace(".worker.json", "-plan.json"))
            if a.sha_file(plan_path) != worker["plan_sha256"]:
                return False
            plan = a.load_json(plan_path)
            if (plan.get("candidate") != worker.get("candidate") or
                    not plan.get("observation", {}).get("failure_reproduction")):
                return False
            report = failure_probe.read_report(worker, path, files=plan["files"])
            return failure_probe.behavioral_report(report)
        except (OSError, ValueError, KeyError, TypeError):
            return False
    calls = worker.get("candidate_calls")
    if calls or Path(path).name.startswith("protected_commands-"):
        observed = False
        for call in calls or []:
            child = Path(call.get("log", "")).resolve()
            if (child.parent != Path(path).resolve().parent or not call.get("log_sha256")
                    or a.sha_file(child) != call["log_sha256"]):
                return False
            if (call.get("status") == "completed" and call.get("exit_code") and
                    behavioral_output(child.read_text(encoding="utf-8", errors="replace"), call["exit_code"])):
                observed = True
        return observed
    return behavioral_output(log.read_text(encoding="utf-8", errors="replace"), worker.get("exit_code"))


def failure_fingerprint(a, folder):
    """Extract normalized failing test, exception and responsible source from sealed logs."""
    observations = []
    for name in ("test_commands", "validation_commands", "protected_commands", "local-verification"):
        path = folder / "evidence" / (name + ".json")
        if not path.is_file():
            continue
        group = a.load_json(path)
        for row in group.get("results", group.get("rows", [])):
            record = row.get("worker_record")
            digest = row.get("worker_record_sha256")
            if not record or not digest or not worker_behavior(a, Path(record), digest):
                continue
            worker = a.load_json(Path(record))
            logs = [Path(worker["log"])]
            logs.extend(Path(c["log"]) for c in worker.get("candidate_calls", []) if c.get("log"))
            for log in logs:
                text = log.read_text(encoding="utf-8", errors="replace")
                tests = re.findall(r"(?m)^(?:FAIL|ERROR): (.+)$", text)
                errors = re.findall(r"(?m)^([A-Za-z_][\w.]*(?:Error|Exception))(?:: (.*))?$", text)
                frames = re.findall(r'File "([^"]+)", line \d+', text)
                if not errors:
                    continue
                frame = frames[-1].replace(chr(92), "/") if frames else ""
                frame = re.split(r"/(?:project|stage)/", frame)[-1]
                frame = re.sub(r"^.*?/((?:tests|snapshot_core)/)", r"\1", frame)
                error = re.sub(r"[A-Za-z]:[/\\][^ ]+|/[^ ]+/stage/", "<path>", errors[-1][1] or "")
                observations.append({"test": tests[-1] if tests else "", "error": errors[-1][0],
                                     "message": error, "path": frame})
    return sorted({gov.digest(o): o for o in observations}.values(), key=gov.digest)


def historical_probe(a, folder, state, tid, signature, target, task):
    """Authenticate a routed failure through the child that owns its sealed receipt."""
    import failure_reproduction as reproduction
    receipt_path = folder / "evidence/candidate-failure-reproduction.json"
    for child in state.get("routed_tasks", {}).values():
        lineage = child.get("lineage") or {}
        ref = lineage.get("failed_probe") or {}
        if (lineage.get("parent_cycle") != folder.name or lineage.get("parent_task") != tid
                or lineage.get("parent_signature") != signature or ref.get("path") != str(receipt_path)
                or lineage.get("candidate") != a.identity(target) or not ref.get("sha256")):
            continue
        if a.sha_file(receipt_path) != ref["sha256"]:
            continue
        receipt = a.load_json(receipt_path)
        finding = receipt["finding"]
        if (receipt.get("candidate") != a.identity(target) or receipt.get("task_signature") != signature
                or not within(canonical_scope(finding["scope"]), canonical_scope(task["scope"]))
                or not set(finding["requirement_ids"]) & set(task.get("requirement_ids", []))):
            continue
        for key in ("assessment", "selection", "summary"):
            artifact = receipt[key]
            path = Path(artifact["path"]).resolve()
            if path.parent != (folder / "evidence" if key == "summary" else folder) or a.sha_file(path) != artifact["sha256"]:
                raise ValueError("Historical failure artifact changed")
        summary = a.load_json(Path(receipt["summary"]["path"]))
        rows = summary["rows"]
        if summary.get("candidate") != a.identity(target) or len(rows) != 1:
            continue
        allowed = {rid: True for rid in task.get("requirement_ids", [])}
        source = reproduction.verify_probe(a, rows[0], folder, a.identity(target), target["files"],
                                           allowed, receipt["configuration"], finding["scope"])
        if source != receipt.get("source"):
            continue
        return finding["requirement_ids"]
    return []


def failure_fingerprints(a, worker_path):
    """Identify the observed test and responsible failure, independent of staging paths.

    The caller authenticates the worker and its log before using these identities.
    """
    worker = a.load_json(Path(worker_path))
    logs = [Path(worker["log"])]
    logs.extend(Path(call["log"]) for call in worker.get("candidate_calls", [])
                if call.get("status") == "completed" and call.get("exit_code"))
    result = set()
    for log in logs:
        text = log.read_text(encoding="utf-8", errors="replace")
        headings = list(re.finditer(r"(?m)^(?:FAIL|ERROR): (.+)$|^_+ (.+?) _+$", text))
        for i, heading in enumerate(headings):
            section = text[heading.end():headings[i + 1].start() if i + 1 < len(headings) else None]
            errors = re.findall(r"(?m)^([A-Za-z_][\w.]*(?:Error|Exception|Failure)(?::[^\n]*)?)$", section)
            frames = re.findall(r'File "([^"]+)", line \d+, in ([^\n]+)', section)
            if not errors or not frames:
                continue
            path, function = frames[-1]
            path = path.replace("\\", "/")
            if "/project/" in path:
                path = path.split("/project/", 1)[1]
            else:
                path = path.rsplit("/", 1)[-1]
            error = re.sub(r"0x[0-9a-fA-F]+", "<address>", errors[-1]).strip()
            test = (heading.group(1) or heading.group(2)).strip()
            result.add(gov.digest([test, error, path, function.strip()]))
    return sorted(result)


def causal_summary(records):
    """Count equivalent measured causes while retaining every exact receipt."""
    counts = Counter(key for record in records for key in set(record.get("causal_keys", [])))
    return {"behavioral_failures": len(records), "causes": dict(sorted(counts.items())),
            "repeated": sorted(key for key, count in counts.items() if count >= 2)}


def history(a, root, state, task):
    """Count sealed behavioral observations on this assignment and its verified parent lineage."""
    tasks = state.get("routed_tasks", {})
    chain, current, signature = {}, task, a.task_signature(task)
    while current["id"] not in chain:
        chain[current["id"]] = signature
        lineage = current.get("lineage") or current.get("origin") or {}
        parent = tasks.get(lineage.get("parent_task"))
        if parent:
            parent_signature = a.task_signature(parent)
        else:
            cycle = lineage.get("parent_cycle", "")
            if not re.fullmatch(r"cycle-\d+-[a-f0-9]+", cycle):
                break
            try:
                contract = a.load_json(Path(root) / "runs" / cycle / "task-contract.json")
                if (contract.get("contract_hash") != gov.digest({k: v for k, v in contract.items() if k != "contract_hash"})
                        or contract.get("task_id") != lineage.get("parent_task")):
                    break
                parent = {"id": contract["task_id"], "scope": contract["scope"],
                          "requirement_ids": contract["requirement_ids"], "lineage": contract.get("lineage")}
                parent_signature = contract["task_revision"]
            except (OSError, ValueError, KeyError, TypeError):
                break
        if parent_signature != lineage.get("parent_signature"):
            break
        if not within(canonical_scope(current["scope"]), canonical_scope(parent["scope"])):
            break
        if not set(current.get("requirement_ids", [])) & set(parent.get("requirement_ids", [])):
            break
        current, signature = parent, parent_signature
    rejections = {r["cycle_id"]: r for r in state.get("rejections", [])}
    records, seen = [], set()
    for tid, signature in chain.items():
        for attempt in state.get("attempts", {}).get(tid, []):
            cycle = attempt.get("cycle_id", "")
            rejection = rejections.get(cycle, {})
            reason = attempt.get("reason", "")
            if (cycle in seen or not re.fullmatch(r"cycle-\d+-[a-f0-9]+", cycle)
                    or attempt.get("outcome") != "failed" or rejection.get("classification") != "behavioral"
                    or rejection.get("task_id") != tid or rejection.get("reason") != reason
                    or not any(reason.startswith(x) for x in BEHAVIOR_REASONS)):
                continue
            folder = (Path(root) / "runs" / cycle).resolve()
            try:
                contract = a.load_json(folder / "task-contract.json")
                target = a.load_json(folder / "target.json")
                staged = folder / "staged-candidate.json"
                if not rejection.get("staged_candidate_sha256") or a.sha_file(staged) != rejection["staged_candidate_sha256"]:
                    continue
                saved = a.load_json(staged)
                if (contract.get("contract_hash") != gov.digest({k: v for k, v in contract.items() if k != "contract_hash"})
                        or contract.get("task_id") != tid or contract.get("task_revision") != signature
                        or target.get("source_id") != attempt.get("source_id") or a.identity(saved["target"]) != a.identity(target)):
                    continue
                proof = folder / "evidence/local-verification.json"
                proof_hash = rejection.get("local_verification_sha256")
                if reason == "Independent local observation measured an application mismatch":
                    if not proof_hash or a.sha_file(proof) != proof_hash:
                        continue
                    rows = a.load_json(proof)
                    failed = [r for r in rows["rows"] if r.get("status") == "assertion_mismatch" and not r.get("passed")]
                    if rows.get("candidate") != a.identity(target) or not failed or any(
                            a.sha_file(Path(r[k])) != r[k + "_sha256"] for r in failed for k in ("plan", "worker_record", "log")):
                        continue
                    failed = [r for r in failed if worker_behavior(a, Path(r["worker_record"]), r["worker_record_sha256"])]
                    if not failed:
                        continue
                    ids = [r["requirement_id"] for r in failed]
                    workers = [r["worker_record"] for r in failed]
                elif reason.startswith("Integration routed to FIX-") and (folder / "evidence/candidate-failure-reproduction.json").is_file():
                    ids = historical_probe(a, folder, state, tid, signature, saved["target"], task)
                    if not ids:
                        continue
                    workers = []  # Probe receipt carries its own authenticated observation.
                else:
                    groups = []
                    for name in ("test_commands", "validation_commands", "protected_commands"):
                        path = folder / "evidence" / (name + ".json")
                        if path.is_file():
                            groups.append(a.load_json(path))
                    failed = [r for g in groups if g.get("source_id") == target["source_id"]
                              for r in g.get("results", []) if r.get("command_exit_code", 0)
                              and not r.get("worker_error") and not r.get("collection_error")
                              and not r.get("integrity_error") and r.get("worker_record")
                              and worker_behavior(a, Path(r["worker_record"]), r.get("worker_record_sha256"))]
                    if not failed:
                        continue
                    ids = contract.get("requirement_ids", [])
                    workers = [r["worker_record"] for r in failed]
                if not set(ids) & set(task.get("requirement_ids", [])):
                    continue
                keys = sorted({key for worker in workers for key in failure_fingerprints(a, worker)})
                records.append({"causal_keys": keys, "cycle": cycle, "task": tid, "signature": signature, "candidate": a.identity(target),
                                "reason": reason, "requirements": sorted(set(ids) & set(task.get("requirement_ids", []))),
                                "receipt": rejection.get("staged_candidate_sha256"),
                                "causes": failure_fingerprint(a, folder)})
                seen.add(cycle)
            except (OSError, ValueError, KeyError, TypeError):
                continue
    return records


def needs_investigation(a, root, state, task, failures):
    """Legacy investigation remains available, while redesign requires adjudicated failures."""
    records = history(a, root, state, task)
    return maintenance(task) or failures >= 2 or bool(task.get("investigate")) or len(records) >= 2 or structural_lineage(a, task, records)


def maintenance(task):
    request = task.get("maintenance") or {}
    return request.get("kind") == "architecture" and len(request.get("rationale", "").strip()) >= 12


def structural_lineage(a, task, records):
    lineage = task.get("lineage") or task.get("origin") or {}
    evidence = lineage.get("evidence_sha256") or {}
    if not records or lineage.get("cause") != "structural" or not evidence:
        return False
    try:
        return all(a.sha_file(Path(path)) == digest for path, digest in evidence.items())
    except OSError:
        return False


def binding(a, cfg, task, base, stage, required, records, gate):
    return {"protocol": RECOVERY_PROTOCOL, "task": a.task_signature(task), "base": a.identity(base), "source": a.identity(stage),
            "requirements": gov.digest(required), "scope": canonical_scope(task["scope"]),
            "dependencies": sorted(task.get("dependencies", [])), "history": gov.digest(records), "gate": gate}


def exhausted_investigation(a, root, state, task, current, gate):
    """Authorize one read-only investigation after the actual repair budget is spent."""
    block = state.get("task_blocks", {}).get(task["id"], {})
    if (block.get("reason") not in ("Three unsuccessful fixes require fresh investigation",
                                    "Linked repair retry budget exhausted")
            and block.get("category") != "behavior_redesign"
            and not block.get("reason", "").startswith("Redesign review rejected:")):
        return None
    records = history(a, root, state, task)
    if len(records) < 3:
        return None
    key = investigation_key(a, task, current, gate, records)
    receipt = Path(root) / "behavior-investigations" / (key + ".json")
    return (key, records) if not receipt.exists() else None


def continuation(a, root, state, task, current, gate):
    """Return an unconsumed reviewed strategy for this exact exhausted assignment."""
    records = history(a, root, state, task)
    key = investigation_key(a, task, current, gate, records)
    path = Path(root) / "behavior-investigations" / (key + ".json")
    if not path.is_file():
        return None
    record = a.load_json(path)
    if (record.get("sha256") != gov.digest({k: v for k, v in record.items() if k != "sha256"})
            or record.get("disposition") != "reviewed_design"):
        return None
    design = Path(record.get("design_receipt") or "")
    if not design.is_file():
        return None
    origin = a.load_json(design).get("origin") or {}
    reviewed = Path(origin.get("path") or "")
    if not reviewed.is_file() or a.sha_file(reviewed) != origin.get("sha256"):
        return None
    # A reviewed strategy grants one engineering attempt. Failed attempts must
    # establish new evidence before another strategy can be dispatched.
    for attempt in state.get("attempts", {}).get(task["id"], []):
        cycle = attempt.get("cycle_id", "")
        if cycle == record.get("cycle") or not re.fullmatch(r"cycle-\d+-[a-f0-9]+", cycle):
            continue
        used = Path(root) / "runs" / cycle / "evidence/reviewed-redesign.json"
        if used.is_file():
            origin = a.load_json(used).get("origin", {})
            if origin.get("path") == str(reviewed):
                import staged_candidate
                if (staged_candidate.reviewed_failure_feedback(a, Path(root), state, task)
                        or staged_candidate.delivered_retry(a, Path(root), state, task)):
                    return {"key": key, "receipt": str(path), "design": str(reviewed)}
                return None
    return {"key": key, "receipt": str(path), "design": str(reviewed)}


def structural_findings(findings, files, scope):
    """Bind structural findings to existing, authorized source and concrete observations."""
    result = []
    for finding in findings:
        if finding.get("cause") != "structural" or any(
                len(str(finding.get(key, "")).strip()) < 8 for key in ("expected", "actual", "repro")):
            continue
        name = re.sub(r":\d+(?::\d+)?$", "", finding.get("location", ""))
        try:
            declared = canonical_scope([finding["scope"]])
            if (name not in files or not within(declared, canonical_scope(scope)) or not matches(name, declared)
                    or not matches(name, canonical_scope(scope))):
                continue
        except (KeyError, ValueError, TypeError):
            continue
        result.append({"id": finding["id"], "path": name, "sha256": files[name]})
    return sorted(result, key=lambda item: item["id"])


def validate_plan(a, plan, bound, task, required, records, within_scope):
    """Validate authority and complete traceability before asking for independent review."""
    if not isinstance(plan, dict) or plan.get("binding") != bound:
        raise ValueError("Redesign binding differs")
    if not maintenance(task) and len(records) < 3 and not (records and plan.get("structural_findings")):
        raise ValueError("Redesign requires three behavioral failures or independently established structural cause")
    scope = plan.get("scope") or []
    if any(not isinstance(path, str) or path == "." or any(c.isspace() for c in path) for path in scope):
        raise ValueError("Redesign scope must name concrete relative files or directories")
    if not scope or len(scope) != len(set(scope)) or not within_scope(scope, task["scope"]):
        raise ValueError("Redesign exceeds approved scope")
    if sorted(plan.get("dependencies", [])) != bound["dependencies"]:
        raise ValueError("Redesign dependencies differ")
    ids = set(task.get("requirement_ids", []))
    if not ids or not ids <= set(required):
        raise ValueError("Redesign has no approved requirements")
    trace = plan.get("trace", [])
    if len(trace) != len(ids) or {r.get("id") for r in trace} != ids:
        raise ValueError("Redesign requirement trace differs")
    for key in ("behavior", "cause", "responsibilities", "reuse", "compatibility", "failure_safety", "comparison", "risks", "negative_checks"):
        if not isinstance(plan.get(key), str) or len(plan[key].strip()) < 12:
            raise ValueError("Redesign lacks " + key)
    if any(not isinstance(r.get(k), str) or len(r[k].strip()) < 8 for r in trace for k in ("responsibility", "verification")):
        raise ValueError("Redesign trace lacks responsibility or verification")
    criteria = plan.get("criteria", [])
    expected = {str(i) for i, _ in enumerate(task.get("criteria", []))}
    if len(criteria) != len(expected) or {r.get("id") for r in criteria} != expected or any(
            len(r.get("verification", "").strip()) < 8 for r in criteria):
        raise ValueError("Redesign criterion trace differs")
    return plan


def bind_trace(design, task):
    """Bind trace labels to the approved assignment before independent review.

    A single requirement or criterion has an unambiguous owner. For multiple
    obligations require explicit matching labels and let validation reject gaps.
    Findings may also appear in model output and are not requirement IDs.
    """
    result = dict(design)
    # Task dependencies are coordinator authority. Technical dependencies belong
    # in the design's responsibility and reuse descriptions.
    result["dependencies"] = sorted(task.get("dependencies", []))
    for field, ids in (("trace", list(task.get("requirement_ids", []))),
                       ("criteria", [str(i) for i, _ in enumerate(task.get("criteria", []))])):
        rows = result.get(field) or []
        by_id = {row.get("id"): row for row in rows}
        if len(ids) == 1 and ids[0] not in by_id and len(rows) == 1:
            by_id[ids[0]] = rows[0]
        result[field] = [dict(by_id[rid], id=rid) for rid in ids if rid in by_id]
    return result


def save(a, root, bound, plan, review, cycle, suffix=""):
    """Store the reviewed decision atomically for exact-bound restart."""
    path = Path(root) / "reviewed-designs" / (gov.digest(bound) + ".json")
    if suffix not in ("", ".correction"):
        raise ValueError("Invalid redesign review attempt")
    proofs = {}
    for name, ending in (("review", ""), ("synthesize", suffix), ("design_review", suffix)):
        source = cycle / (name + ending + ".result.json")
        proofs[name] = {"path": str(source), "sha256": a.sha_file(source)}
    record = {"binding": bound, "plan": plan, "review": review, "proofs": proofs}
    record["sha256"] = gov.digest(record)
    gov.atomic(path, record)
    return path


def load(a, root, bound, task, required, records, within_scope, files):
    path = Path(root) / "reviewed-designs" / (gov.digest(bound) + ".json")
    if not path.exists():
        return None
    record = a.load_json(path)
    if (record.get("sha256") != gov.digest({k: v for k, v in record.items() if k != "sha256"})
            or record.get("binding") != bound or record["review"].get("decision") != "approve"
            or record["review"].get("plan_sha256") != gov.digest(record["plan"])):
        raise ValueError("Reviewed redesign receipt differs")
    documents = {}
    for name in ("review", "synthesize", "design_review"):
        ref = record["proofs"][name]
        source = Path(ref["path"]).resolve(strict=True)
        if (source.parent.parent != (Path(root) / "runs").resolve()
                or source.name not in (name + ".result.json", name + ".correction.result.json")
                or a.sha_file(source) != ref["sha256"]):
            raise ValueError("Reviewed redesign role proof differs")
        documents[name] = a.load_json(source)
    reviewed = bind_review({k: v for k, v in documents["design_review"].items() if k != "binding"}, record["plan"], task)
    structural = structural_findings(documents["review"].get("findings", []), files, task["scope"])
    if (reviewed != record["review"] or documents["synthesize"].get("action") != "redesign"
            or record["plan"].get("structural_findings") != structural
            or bind_trace(documents["synthesize"].get("design") or {}, task) != {k: v for k, v in record["plan"].items() if k not in ("binding", "structural_findings")}):
        raise ValueError("Reviewed redesign role output differs")
    validate_plan(a, record["plan"], bound, task, required, records, within_scope)
    validate_review(record["review"], record["plan"], bound, task)
    return path, record


def bind_review(review, plan, task):
    """An approval covers the exact hashed plan presented to the reviewer."""
    if review.get("decision") != "approve" or review.get("plan_sha256") != gov.digest(plan):
        return review
    return dict(review, requirements=sorted(task.get("requirement_ids", [])),
                criteria=[str(i) for i, _ in enumerate(task.get("criteria", []))], scope=sorted(plan["scope"]))


def validate_review(review, plan, bound, task):
    if (review.get("decision") != "approve" or review.get("plan_sha256") != gov.digest(plan)
            or sorted(review.get("requirements", [])) != sorted(task.get("requirement_ids", []))
            or sorted(review.get("criteria", [])) != sorted(str(i) for i, _ in enumerate(task.get("criteria", [])))
            or sorted(review.get("scope", [])) != sorted(plan["scope"]) or len(review.get("rationale", "").strip()) < 12):
        raise ValueError("Independent redesign review is incomplete or differs")


def delivered_review(reviews, plan, metrics_path, changes_path, allowed, proof_paths):
    """Require independent assessment of the delivered architecture and behavior."""
    for review in reviews:
        if not review or review.get("status") != "pass" or review.get("plan_sha256") != gov.digest(plan):
            return False
        evidence = set(review.get("evidence", []))
        if (not {str(metrics_path), str(changes_path)} <= evidence or not evidence <= set(allowed)
                or not evidence & set(proof_paths) or len(review.get("rationale", "").strip()) < 20):
            return False
    return bool(reviews)


def measure_scope(a, stage, files, scope):
    """Measure actual Python decisions and repeated conditions in the approved scope.

    Other languages are listed as unmeasured rather than assigned invented scores.
    """
    decisions, functions, conditions, unmeasured = 0, 0, Counter(), []
    per_file, owners = {}, {}
    for name in sorted(files):
        if not a.scoped(name, scope):
            continue
        path = a.safe_path(Path(stage), name)
        if not path.is_file():
            continue
        if path.suffix != ".py" or path.stat().st_size > 2_000_000:
            unmeasured.append(name)
            continue
        try:
            tree = ast.parse(path.read_bytes())
        except (SyntaxError, ValueError, OSError):
            unmeasured.append(name)
            continue
        file_decisions, file_functions = 0, 0
        for node in ast.walk(tree):
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                functions += 1
                file_functions += 1
            if isinstance(node, (ast.If, ast.For, ast.AsyncFor, ast.While, ast.ExceptHandler, ast.IfExp, ast.comprehension)):
                decisions += 1
                file_decisions += 1
            if isinstance(node, ast.BoolOp):
                decisions += len(node.values) - 1
                file_decisions += len(node.values) - 1
            if isinstance(node, ast.Match):
                decisions += len(node.cases)
                file_decisions += len(node.cases)
            if isinstance(node, (ast.If, ast.While, ast.IfExp)):
                key = ast.dump(node.test, include_attributes=False)
                conditions[key] += 1
                entry = owners.setdefault(key, {"expression": ast.unparse(node.test), "files": []})
                if name not in entry["files"]:
                    entry["files"].append(name)
        per_file[name] = {"decisions": file_decisions, "functions": file_functions}
    return {"ast_decisions": decisions, "functions": functions,
            "repeated_conditions": sum(n - 1 for n in conditions.values() if n > 1),
            "unmeasured": unmeasured, "files": per_file,
            "shared_conditions": [v for v in owners.values() if len(v["files"]) > 1]}


def structure_delta(a, before_root, before_files, after_root, after_files, scope):
    """Compare changed function responsibilities and call sites in the same scope."""
    def functions(root, files):
        result = {}
        for name in sorted(files):
            if not name.endswith(".py") or not a.scoped(name, scope):
                continue
            try:
                tree = ast.parse(a.safe_path(Path(root), name).read_bytes())
            except (OSError, SyntaxError, ValueError):
                continue
            def visit(node, prefix=""):
                for child in ast.iter_child_nodes(node):
                    if isinstance(child, (ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
                        qualified = prefix + child.name
                        if not isinstance(child, ast.ClassDef):
                            nodes = list(ast.walk(child))
                            calls = Counter(ast.unparse(n.func) for n in nodes if isinstance(n, ast.Call))
                            tests = [ast.unparse(n.test) for n in nodes if isinstance(n, (ast.If, ast.While, ast.IfExp))]
                            result[name + "::" + qualified] = {"line": child.lineno, "calls": dict(calls),
                                "conditions": tests, "body": gov.digest(ast.dump(child, include_attributes=False))}
                        visit(child, qualified + ".")
                    else:
                        visit(child, prefix)
            visit(tree)
        return result
    before, after = functions(before_root, before_files), functions(after_root, after_files)
    return {key: {"before": before.get(key), "after": after.get(key)}
            for key in sorted(before.keys() | after.keys())
            if (before.get(key) or {}).get("body") != (after.get(key) or {}).get("body")}
