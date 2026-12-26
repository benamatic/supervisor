"""Final oversight proof construction and validation. All reads are supervisor-owned."""
from pathlib import Path
import json
import hashlib
from functools import lru_cache

import governance as gov

VERSION = 10
BATCH_SIZE = 50


@lru_cache(maxsize=128)
def _decode_receipt(raw):
    return json.loads(raw)


def verified_receipt(path, expected):
    """Revalidate bytes on every use; reuse decoding only for identical content.

    Returned records are read-only by convention. Large records bypass the cache.
    """
    raw = Path(path).read_bytes()
    if hashlib.sha256(raw).hexdigest() != expected:
        raise ValueError("Verification receipt changed: " + str(path))
    return (_decode_receipt if len(raw) <= 65536 else _decode_receipt.__wrapped__)(raw)


def provider_block(plan, rid):
    """Only the canonical provider/build prerequisite is dischargeable by guest proof."""
    platform = plan.get("guest_acceptance", {}).get(rid)
    declared = plan.get("acceptance_prerequisites", {}).get(rid)
    if declared:
        return bool(platform and declared.get("kind") == "provider" and declared.get("platform") == platform
                    and declared.get("reason") == plan.get("checks", {}).get(rid, {}).get("blocked"))
    return bool(platform and plan.get("checks", {}).get(rid, {}).get("blocked") ==
                "A smoke-checked " + platform + " provider and approved build recipe are required")


def require_available(plan, ids=None, resolved=()):
    """Keep deferred acceptance prerequisites from being credited as proof."""
    if plan.get("adoption", {}).get("version") != 3:
        return
    blocked = {rid: check["blocked"] for rid, check in plan["checks"].items()
               if "blocked" in check and not (rid in resolved and provider_block(plan, rid)) and (ids is None or rid in ids)}
    if blocked:
        raise ValueError("Acceptance prerequisites remain: " + "; ".join(
            rid + ": " + reason for rid, reason in sorted(blocked.items())))


def native_artifact_source(config):
    """Identify a verified Python application archive when one is available."""
    import zipfile
    artifact = config.get("artifact") or {}
    path = Path(artifact.get("path", ""))
    if not artifact.get("sha256") or not path.is_file() or a_sha(path) != artifact["sha256"]:
        return None
    if not zipfile.is_zipfile(path):
        return None
    with zipfile.ZipFile(path) as archive:
        if "__main__.py" not in archive.namelist() or archive.getinfo("__main__.py").file_size > 16000:
            return None
    return {"path": str(path), "sha256": artifact["sha256"], "member": "__main__.py"}


def add_native(cfg, root, checkpoint, index, rows):
    """Extend the final index using only independently verified approved native plans."""
    from native_qa.integration import policy, manager, environment, test_identity, applicable_checks, check_plan
    p = policy(cfg)
    if not p:
        return index
    m = manager(root, p, readonly=True)
    by_id = {row["id"]: row for row in rows}
    if len(by_id) != len(rows):
        raise ValueError("Duplicate native coverage")
    covered = set()
    for check in applicable_checks(p, index["requirements"]):
        row = by_id.get(check["id"], {})
        config = environment(p, check, checkpoint, root)
        if (row.get("status") != "passed" or row.get("platform") != check["platform"]
                or not m.verify(row.get("evidence"), project=p["project"], platform=check["platform"],
                    candidate=checkpoint, config=config, test_id=test_identity(p, check), actions=check_plan(check))):
            raise ValueError("Missing current native coverage: " + check["id"])
        path = m.root / (row["evidence"] + ".json")
        import hashlib
        result_hash = hashlib.sha256(path.read_bytes()).hexdigest()
        artifact_source = native_artifact_source(config)
        for rid in check["requirements"]:
            if rid not in index["requirements"]:
                raise ValueError("Unknown native requirement: " + rid)
            entry = index["requirements"][rid]
            base = {"requirement": rid, "definition": entry["definition"],
                    "checkpoint": checkpoint, "gate": index["gate"],
                    "summary_sha256": index["summary_sha256"], "receipt_sha256": index["receipt_sha256"]}
            for n, action in enumerate([{"operation": "assert"}] if check.get("guest_job") else check["actions"]):
                if action["operation"] != "assert":
                    continue
                item = dict(base, assertion="native:" + check["id"] + ":" + str(n),
                            source="approved native plan", source_sha256=test_identity(p, check),
                            result=str(path), result_sha256=result_hash, platform=check["platform"],
                            build=config["build"], artifact_sha256=config["artifact_sha256"])
                source = m.root / (row["evidence"] + ("-job.json" if check.get("guest_job") else ".json"))
                item.update(source=str(source), source_sha256=hashlib.sha256(source.read_bytes()).hexdigest(),
                            native_check=check)
                if artifact_source:
                    item["artifact_source"] = artifact_source
                entry["proofs"][gov.digest(item)] = item
            covered.add((rid, check["platform"]))
    for rid, platforms in p.get("required_platforms", {}).items():
        if rid in index["requirements"] and any((rid, platform) not in covered and
                p.get("guest_acceptance", {}).get(rid) != platform for platform in platforms):
            raise ValueError("Missing required native platform plan: " + rid)
    return index


def add_guest_acceptance(cfg, root, checkpoint, index, rows, definitions):
    from native_qa.integration import verify_guest_acceptance, manager, environment, policy
    if not verify_guest_acceptance(cfg, root, checkpoint, rows, definitions):
        raise ValueError("Missing current QA-selected guest acceptance")
    store = manager(root, cfg["native_qa"], readonly=True)
    for row in rows:
        rid = row["request"]["requirement_id"]
        entry = index["requirements"][rid]
        receipt = store.root / (row["evidence"] + ".json")
        job = store.root / (row["evidence"] + "-job.json")
        item = {"requirement": rid, "definition": entry["definition"], "checkpoint": checkpoint,
                "gate": index["gate"], "summary_sha256": index["summary_sha256"],
                "receipt_sha256": index["receipt_sha256"], "assertion": "native:guest:" + rid,
                "source": str(job), "source_sha256": a_sha(job), "result": str(receipt),
                "result_sha256": a_sha(receipt), "platform": row["platform"]}
        config = environment(policy(cfg), {"platform": row["platform"]}, checkpoint, root)
        artifact_source = native_artifact_source(config)
        if artifact_source:
            item["artifact_source"] = artifact_source
        entry["proofs"][gov.digest(item)] = item
    return index


def a_sha(path):
    import hashlib
    return hashlib.sha256(path.read_bytes()).hexdigest()


def build(a, cfg, root, state, ledger, checkpoint, gate, *, publish=False):
    """Reuse sealed ordinary-project proof only after checking every bound input."""
    cache = None
    if (cfg.get("mode") == "project" and cfg.get("approved_plan")
            and not any(cfg.get(k) for k in ("native_qa", "change_qa", "observe_unittest_baseline", "release_evidence"))):
        decision = next((d for d in reversed(state.get("decisions", []))
                         if d.get("outcome") == "accepted" and d.get("checkpoint") == checkpoint
                         and "test_commands" in d.get("validation", {})), None)
        if decision:
            plan = Path(cfg["approved_plan"]["path"])
            if a.sha_file(plan) != cfg["approved_plan"]["sha256"]:
                raise ValueError("Approved plan changed")
            if json.loads(plan.read_text(encoding="utf-8-sig")).get("adoption", {}).get("version") == 3:
                code = {name: a.sha_file(Path(__file__).with_name(name)) for name in
                        ("qa_coverage.py", "local_observation.py", "codex_access.py", "unittest_observation.py")}
                key = gov.digest([VERSION, checkpoint, gate, ledger, decision, cfg, code])
                cache = Path(root) / "verification-index" / ("proof-" + key + ".json")
                if cache.is_file():
                    record = json.loads(cache.read_text(encoding="utf-8"))
                    payload = record.get("payload", {})
                    if record.get("sha256") != gov.digest(payload) or payload.get("key") != key:
                        raise ValueError("Verification proof index changed")
                    if all(Path(p).is_file() and a.sha_file(Path(p)) == h
                           for p, h in payload["files"].items()) and all(
                            sorted(p.name for p in Path(folder).iterdir() if p.is_file()) == names
                            for folder, names in payload["directories"].items()):
                        return payload["index"]
    index = _build(a, cfg, root, state, ledger, checkpoint, gate, publish=publish)
    if cache and publish:
        cycle = (Path(root) / "runs" / decision["cycle_id"]).resolve(strict=True)
        if cycle.parent != (Path(root) / "runs").resolve():
            raise ValueError("Invalid verification index cycle")
        folders = []
        seen = set()
        while cycle not in seen:
            seen.add(cycle)
            folders.extend((cycle, cycle / "evidence"))
            retry = cycle / "guest-retry.json"
            if not retry.is_file():
                retry = cycle / "staged-reuse.json"
            if not retry.is_file():
                break
            cycle = (Path(root) / "runs" / json.loads(retry.read_text(encoding="utf-8"))["previous_cycle"]).resolve(strict=True)
            if cycle.parent != (Path(root) / "runs").resolve():
                raise ValueError("Invalid verification index origin")
        else:
            raise ValueError("Cyclic verification index origin")
        directories = {str(folder): sorted(p.name for p in folder.iterdir() if p.is_file()) for folder in folders}
        files = {str(Path(folder) / name) for folder, names in directories.items() for name in names}
        bound = {}
        for ref in decision["validation"].values():
            if isinstance(ref, dict) and ref.get("path") and ref.get("sha256"):
                bound[ref["path"]] = ref["sha256"]
        for entry in index["requirements"].values():
            for proof in entry["proofs"].values():
                files.update(proof[field] for field in ("source", "result", "log")
                             if proof.get(field) and Path(proof[field]).is_file())
                for field in ("source", "result", "log"):
                    if proof.get(field) and proof.get(field + "_sha256") and Path(proof[field]).is_file():
                        bound[proof[field]] = proof[field + "_sha256"]
        if index.get("engineering_record"):
            files.add(index["engineering_record"]["path"])
        files.update(index.get("readable_evidence", {}))
        if any(not Path(p).is_file() or a.sha_file(Path(p)) != digest for p, digest in bound.items()):
            raise ValueError("Verification index input changed while sealing")
        payload = {"key": key, "index": index, "directories": directories,
                   "files": {str(p): a.sha_file(Path(p)) for p in sorted(files)}}
        gov.atomic(cache, {"sha256": gov.digest(payload), "payload": payload})
    return index


def _build(a, cfg, root, state, ledger, checkpoint, gate, *, publish=False):
    import routed
    import project_runner
    import codex_access

    definitions = routed.applicable(ledger, [])
    if not definitions:
        raise ValueError("No delivered requirements to review")
    for rid, definition in definitions.items():
        for platform in definition.get("native_platforms", []):
            if (not any(rid in check["requirements"] and check["platform"] == platform
                        for check in (cfg.get("native_qa") or {}).get("checks", []))
                    and (cfg.get("native_qa") or {}).get("guest_acceptance", {}).get(rid) != platform):
                raise ValueError("Required native platform has no approved check: " + rid)
    binding = cfg.get("approved_plan") or {}
    plan = json.loads(Path(binding["path"]).read_text(encoding="utf-8-sig")) if binding else {}
    deferred = plan.get("adoption", {}).get("version") == 3
    group_name = "protected_commands" if cfg.get("mode") == "project" and not deferred else "test_commands"
    decision = next((d for d in reversed(state["decisions"]) if d.get("outcome") == "accepted"
                     and d.get("checkpoint") == checkpoint and group_name in d.get("validation", {})), None)
    if not decision:
        raise ValueError("No current accepted verification for final review")
    cycle = (Path(root) / "runs" / decision["cycle_id"]).resolve()
    if cycle.parent != (Path(root) / "runs").resolve():
        raise ValueError("Invalid verification cycle")
    validation = decision["validation"]
    receipt = validation.get("engineering_verification") or validation.get("independent_qa") or {}
    receipt_path = Path(receipt.get("path", "")).resolve()
    if receipt_path.parent != cycle / "evidence" or not receipt_path.is_file():
        raise ValueError("Final verification receipt changed")
    receipt_data = verified_receipt(receipt_path, receipt["sha256"])
    if receipt_data.get("candidate") != checkpoint or receipt_data.get("passed") is not True:
        raise ValueError("Final verification receipt does not match candidate")
    checks = {name: validation[name] for name in ("validation_commands", "test_commands", "protected_commands", "native_replay", "native_verification", "local_verification", "candidate_inventory")
              if name in validation}
    if "native_replay" in checks:
        ref = checks["native_replay"]
        path = Path(ref["path"]).resolve()
        if (path not in (cycle / "evidence/native-replay.json", cycle / "evidence/native-diagnostic-replay.json")
                or a.sha_file(path) != ref["sha256"]
                or json.loads(path.read_text(encoding="utf-8")).get("candidate") != checkpoint):
            raise ValueError("Native repair replay evidence changed")
    inventory_path = None
    if "candidate_inventory" in checks:
        ref = checks["candidate_inventory"]
        inventory_path = Path(ref["path"]).resolve()
        if inventory_path != cycle / "evidence/candidate-inventory.json":
            raise ValueError("Candidate inventory path differs")
        inventory = verified_receipt(inventory_path, ref["sha256"])
        if inventory.get("candidate") != checkpoint or inventory.get("baseline") != a.load_json(cycle / "base.json"):
            raise ValueError("Candidate inventory identity differs")
    baseline = None
    if cfg.get("observe_unittest_baseline"):
        path = cycle / "evidence/unittest-baseline.json"
        baseline = {"path": str(path), "sha256": a.sha_file(path)}
    impact = validation.get("change_qa")
    if impact:
        path = Path(impact["path"]).resolve()
        if (path != cycle / "evidence/change-qa.json" or a.sha_file(path) != impact["sha256"]
                or any(c["status"] != "executed" for c in json.loads(path.read_text(encoding="utf-8"))["checks"])):
            raise ValueError("Final verification requires fresh protected checks")
    check_hash = gov.digest({**({"change_qa": impact} if impact else {}),
                             "candidate": checkpoint, "contract": receipt_data["contract_hash"],
                             "requirements": definitions, "checks": checks, "baseline_observation": baseline,
                             "suite": (cfg.get("protected_suite") or {}).get("sha256"),
                             "runtime": (cfg.get("execution_worker") or {}).get("manifest_sha256")})
    if (receipt_data.get("evidence_sha256") != check_hash
            or receipt.get("evidence_sha256") != gov.digest({"check_evidence_sha256": check_hash,
                                                            "qa_sha256": receipt["sha256"]})):
        raise ValueError("Final check evidence does not match the verification receipt")
    group = validation[group_name]
    summary = Path(group["path"]).resolve()
    if summary != cycle / "evidence" / (group_name + ".json"):
        raise ValueError("Final check summary changed")
    document = verified_receipt(summary, group["sha256"])
    if any(document.get(k) != checkpoint[k] for k in ("source_id", "tree_id")):
        raise ValueError("Final check summary belongs to another candidate")
    rows = document["results"]
    index = {}
    if cfg.get("mode") == "project" and deferred:
        import check_execution
        execution_plan = a.load_json(cycle / "evidence/project-qa-plan.json")
        if execution_plan.get("candidate") != checkpoint:
            raise ValueError("Project check plan changed")
        for name in ("validation_commands", "test_commands"):
            path = cycle / "evidence" / (name + ".json")
            ref = validation[name]
            if str(path) != ref["path"] or a.sha_file(path) != ref["sha256"]:
                raise ValueError("Project check summary changed")
            codex_access.project_check_evidence(path, cycle)
            results = a.load_json(path)["results"]
            if (len(results) != len(cfg.get(name, [])) or (name == "test_commands" and not results)
                    or any(r.get("exit_code") != 0 or r.get("worker_error") or r.get("collection_error") for r in results)):
                raise ValueError("Final project checks did not pass")
            for row in results:
                worker = verified_receipt(Path(row["worker_record"]), row["worker_record_sha256"])
                if row.get("reused_from"):
                    if not check_execution.compatible_row(a, cfg, definitions, name, row, execution_plan):
                        raise ValueError("Retained project check boundary changed")
                elif worker.get("candidate") != checkpoint or worker.get("exit_code") != 0 or worker.get("worker_released") is not True:
                    raise ValueError("Project checks do not match the final candidate")
        # Aggregate command success is a prerequisite, never criterion proof.
        # Deferred criteria require protected assertions, native evidence or
        # independently measured local observations below.
    if cfg.get("mode") == "project":
        rules = project_runner.selected_checks(cfg, definitions)
        protected_group = validation.get("protected_commands", {})
        if rules:
            protected_summary = Path(protected_group.get("path", "")).resolve()
            if protected_summary != cycle / "evidence/protected_commands.json":
                raise ValueError("Final protected check summary changed")
            protected_document = verified_receipt(protected_summary, protected_group["sha256"])
            if any(protected_document.get(k) != checkpoint[k] for k in ("source_id", "tree_id")):
                raise ValueError("Final protected summary belongs to another candidate")
            codex_access.project_check_evidence(protected_summary, cycle)
            protected_rows = protected_document["results"]
        else:
            protected_rows = []
        # A repair can include a separately bound temporary replay. Only the
        # approved suite contributes to final criterion coverage.
        selected_rows = [(row.get("check_index", i), row) for i, row in enumerate(protected_rows)
                         if row.get("check_index", i) < len(rules)]
        protected_rows = dict(selected_rows)
        if len(selected_rows) != len(rules) or set(protected_rows) != set(range(len(rules))):
            raise ValueError("Final protected check count differs")
        for i, rule in enumerate(rules):
            row = protected_rows[i]
            worker_path = Path(row["worker_record"])
            worker = verified_receipt(worker_path, row["worker_record_sha256"])
            expected = rule.get("expected_tests") or []
            command = [v.replace("{suite}", cfg["protected_suite"]["root"]) for v in rule["argv"]]
            if (not expected or row.get("project_command") != command
                    or row.get("exit_code") != 0 or row.get("worker_error") or row.get("collection_error")
                    or worker.get("candidate") != checkpoint or worker.get("exit_code") != 0
                    or worker.get("worker_released") is not True or worker.get("collection_error")
                    or worker.get("failed_test_identities")
                    or worker.get("expected_tests") != expected
                    or sorted(worker.get("executed_test_identities") or []) != sorted(expected)
                    or (cfg.get("approved_plan") and
                        (worker.get("attempt") or {}).get("purpose", "verification") != "verification")):
                raise ValueError("Protected tests were not verified for the current candidate")
            for test in expected:
                if rule.get("runner", "blackbox-unittest") == "blackbox-unittest":
                    calls = [c for c in row.get("candidate_calls", []) if c.get("test_identity") == test]
                    # The trusted assertion verdict establishes success, including
                    # when an invalid-input test expects a nonzero candidate exit.
                    if (not calls or worker.get("calls_by_test", {}).get(test) != len(calls)
                            or any(type(c.get("exit_code")) is not int for c in calls)):
                        raise ValueError("Protected candidate calls were not verified")
                assertion = (Path(cfg["protected_suite"]["root"]) / test.split("::")[0]).resolve()
                for rid in rule.get("requirement_ids") or definitions:
                    if rid in definitions:
                        index.setdefault(rid, []).append({"assertion": test, "source": str(assertion),
                            "source_sha256": a.sha_file(assertion), "result": str(worker_path),
                            "result_sha256": row["worker_record_sha256"], "protected": True})
    elif cfg.get("mode") == "fixture":
        if not rows or any(r.get("exit_code") != 0 or r.get("worker_error") for r in rows):
            raise ValueError("Fixture checks did not pass")
        for rid in definitions:
            index[rid] = [{"assertion": "fixture:" + gov.digest(r.get("argv")),
                           "source": "fixture command", "source_sha256": gov.digest(r.get("argv")),
                           "result": str(summary), "result_sha256": group["sha256"]} for r in rows]
    else:
        raise ValueError("Unsupported final review profile")
    if "local_verification" in checks:
        import local_observation
        observations = local_observation.verify(a, checks["local_verification"], cycle, checkpoint, definitions,
                                                project_runner.check_configuration(cfg))
        reviewed = {c["id"]: c for c in receipt_data.get("criteria", [])}
        for rid, row in observations.items():
            criterion = reviewed.get(rid, {})
            if (criterion.get("status") != "pass" or
                    not {row["plan"], row["worker_record"]} <= set(criterion.get("evidence", []))):
                raise ValueError("Missing complete independent observation review: " + rid)
            index.setdefault(rid, []).append({"assertion": "local-observation:" + gov.digest(row["request"]),
                "source": row["plan"], "source_sha256": row["plan_sha256"], "result": row["worker_record"],
                "result_sha256": row["worker_record_sha256"], "log": row["log"], "log_sha256": row["log_sha256"],
                "criterion_review": criterion["rationale"],
                **{k: row[k] for k in ("pytest_report", "pytest_report_sha256") if k in row}})
    if inventory_path is not None:
        ref = checks["candidate_inventory"]
        for criterion in receipt_data.get("criteria", []):
            rid = criterion.get("id")
            if rid in index and criterion.get("status") == "pass" and ref["path"] in criterion.get("evidence", []):
                index[rid].append({"assertion": "candidate-inventory:preservation", "source": ref["path"],
                                   "source_sha256": ref["sha256"], "result": ref["path"],
                                   "result_sha256": ref["sha256"]})
    output = {}
    for rid, definition in definitions.items():
        proof = ledger.get("verification", {}).get(rid, {})
        if (ledger["lifecycle"].get(rid) != "delivered" or proof.get("status") != "verified"
                or proof.get("definition") != gov.digest(definition) or proof.get("candidate") != checkpoint
                or proof.get("gate_sha256") != gate or proof.get("evidence_sha256") != receipt.get("evidence_sha256")):
            raise ValueError("Missing current requirement verification: " + rid)
        entries = {}
        for item in index.get(rid, []):
            item = dict(item, requirement=rid, definition=gov.digest(definition),
                        checkpoint=checkpoint, gate=gate, summary_sha256=group["sha256"],
                        receipt_sha256=receipt["sha256"])
            entries[gov.digest(item)] = item
        output[rid] = {"definition": gov.digest(definition), "proofs": entries}
    result = {"version": VERSION, "checkpoint": checkpoint, "gate": gate, "requirements": output,
              "summary_sha256": group["sha256"], "receipt_sha256": receipt["sha256"]}
    # A guest-only retry may retain an earlier engineering proposal. Follow its
    # recorded origin and verify the candidate before exposing the proposal.
    origin = cycle
    seen = set()
    expected_result_hash = None
    while (origin / "guest-retry.json").is_file() or (origin / "staged-reuse.json").is_file():
        if origin in seen:
            raise ValueError("Cyclic engineering evidence")
        seen.add(origin)
        link = origin / "guest-retry.json"
        if not link.is_file():
            link = origin / "staged-reuse.json"
        retry = json.loads(link.read_text(encoding="utf-8"))
        if retry.get("candidate", retry.get("original_candidate")) != checkpoint:
            raise ValueError("Engineering retry candidate differs")
        expected_result_hash = retry["result_sha256"]
        origin = (Path(root) / "runs" / retry["previous_cycle"]).resolve()
        if origin.parent != (Path(root) / "runs").resolve() or a.load_json(origin / "target.json") != checkpoint:
            raise ValueError("Engineering origin differs from candidate")
    contract = json.loads((origin / "task-contract.json").read_text(encoding="utf-8"))
    if a.load_json(origin / "target.json") != checkpoint:
        raise ValueError("Engineering target differs from candidate")
    engineering = origin / (contract["queue"] + ".result.json")
    if engineering.is_file():
        data = json.loads(engineering.read_text(encoding="utf-8"))
        binding = data.get("binding", {})
        if (binding.get("attempt_id") != origin.name or binding.get("task_id") != decision["task_id"]
                or (expected_result_hash and a.sha_file(engineering) != expected_result_hash)):
            raise ValueError("Engineering result binding differs")
        result["engineering_record"] = {"path": str(engineering), "sha256": a.sha_file(engineering),
                                        "candidate": checkpoint}
    journal = cycle / "promotion.json"
    if journal.is_file():
        promotion = json.loads(journal.read_text(encoding="utf-8"))
        if (promotion.get("status") != "committed" or any(
                promotion.get("target", {}).get(k) != checkpoint[k] for k in ("source_id", "tree_id"))):
            raise ValueError("Promotion journal does not match the checkpoint")
        for rid, entry in output.items():
            item = {"requirement": rid, "definition": entry["definition"], "checkpoint": checkpoint,
                    "gate": gate, "summary_sha256": group["sha256"], "receipt_sha256": receipt["sha256"],
                    "assertion": "promotion:local", "source": str(journal), "source_sha256": a.sha_file(journal),
                    "result": str(journal), "result_sha256": a.sha_file(journal)}
            entry["proofs"][gov.digest(item)] = item
    release_evidence = cfg.get("release_evidence")
    if release_evidence:
        path = Path(release_evidence["path"]).resolve(strict=True)
        if a.sha_file(path) != release_evidence["sha256"]:
            raise ValueError("Release evidence changed")
        report = json.loads(path.read_text(encoding="utf-8"))
        if report.get("candidate") != checkpoint or report.get("promotion_sha256") != a.sha_file(journal):
            raise ValueError("Release evidence differs from promotion")
        for source in report.get("original_source_comparison", []) + report.get("prior_evidence", []):
            expected = source.get("current_sha256", source.get("sha256"))
            if a.sha_file(Path(source["path"])) != expected:
                raise ValueError("Preserved source or evidence changed")
        archive = report.get("archive")
        if archive:
            stat = Path(archive["path"]).stat()
            import datetime
            if (stat.st_size != archive["bytes"] or datetime.datetime.fromtimestamp(
                    stat.st_mtime, datetime.timezone.utc).isoformat() != archive["last_write_utc"]):
                raise ValueError("Archived VM metadata changed")
        result["validated_release"] = {
            "report": str(path), "sha256": release_evidence["sha256"],
            "observations": report.get("observations", []),
            "preserved_sources_verified": len(report.get("original_source_comparison", [])),
            "prior_records_verified": len(report.get("prior_evidence", [])),
            "archive_metadata_verified": bool(archive),
            "archive_hash_scope": "previous session" if archive else None,
            "remote_actions": report.get("remote_actions")}
        for rid, entry in output.items():
            item = {"requirement": rid, "definition": entry["definition"], "checkpoint": checkpoint,
                    "gate": gate, "summary_sha256": group["sha256"], "receipt_sha256": receipt["sha256"],
                    "assertion": "release:preservation", "source": str(path), "source_sha256": release_evidence["sha256"],
                    "result": str(path), "result_sha256": release_evidence["sha256"]}
            entry["proofs"][gov.digest(item)] = item
        for observation in report.get("observations", []):
            rid = observation["requirement"]
            log = Path(observation["log"]).resolve(strict=True)
            if (rid not in output or observation.get("candidate") != checkpoint
                    or observation.get("exit_code") != 0 or a.sha_file(log) != observation["log_sha256"]
                    or log.read_text(encoding="utf-8").strip() != observation["actual"]):
                raise ValueError("Release observation differs from its candidate or log")
            expected = observation.get("expected")
            actual = json.loads(observation["actual"]) if isinstance(expected, (dict, list)) else observation["actual"]
            if actual != expected:
                raise ValueError("Release observation did not meet its expected result")
            entry = output[rid]
            item = {"requirement": rid, "definition": entry["definition"], "checkpoint": checkpoint,
                    "gate": gate, "summary_sha256": group["sha256"], "receipt_sha256": receipt["sha256"],
                    "assertion": "release:observation:" + observation["id"], "source": str(path),
                    "source_sha256": release_evidence["sha256"], "result": str(log),
                    "result_sha256": observation["log_sha256"]}
            entry["proofs"][gov.digest(item)] = item
    native = validation.get("native_verification")
    if native:
        path = Path(native["path"]).resolve()
        if path != cycle / "evidence/native-verification.json" or a.sha_file(path) != native["sha256"]:
            raise ValueError("Native verification receipt changed")
        data = json.loads(path.read_text(encoding="utf-8"))
        if data.get("candidate") != checkpoint:
            raise ValueError("Native verification candidate differs")
        checks["native_verification"] = native
        # Native receipts are included in the verification digest below.
        add_native(cfg, root, checkpoint, result, data["rows"])
        if (cfg.get("native_qa") or {}).get("guest_acceptance"):
            add_guest_acceptance(cfg, root, checkpoint, result, data.get("guest_acceptance", []), definitions)
            from native_qa.integration import environment, policy, diagnostic_plan
            native = policy(cfg)
            session_files = set()
            store = __import__("native_qa.integration", fromlist=["manager"]).manager(root, native, readonly=True)
            for name, record in data.get("guest_session_records", {}).items():
                session_path = Path(record["path"]).resolve()
                if (session_path != cycle / "evidence" / name or a.sha_file(session_path) != record["sha256"]):
                    raise ValueError("Guest session record changed")
                session_files.add(str(session_path))
                session = json.loads(session_path.read_text(encoding="utf-8"))
                if name == "guest-selection-context.json":
                    if session["candidate"] != checkpoint:
                        raise ValueError("Guest readiness candidate differs")
                    for report in session["live_environment_reports"].values():
                        observation = store.describe(report["evidence"])
                        if observation["candidate"] != checkpoint or observation["lease"] != report["lease"]:
                            raise ValueError("Guest readiness lease differs")
                        receipt = Path(observation["artifact"])
                        session_files.update((str(receipt), str(receipt.with_name(receipt.stem + "-job.json"))))
                if name == "guest-recovery-result.json":
                    for initial in session["initial"]:
                        observation = store.describe(initial["evidence"])
                        if observation["candidate"] != checkpoint or observation["lease"] != initial["retained_lease"]:
                            raise ValueError("Guest recovery lease differs")
                        receipt = Path(observation["artifact"])
                        session_files.update((str(receipt), str(receipt.with_name(receipt.stem + "-job.json"))))
            result["guest_session_files"] = sorted(session_files)
            guest = []
            for row in data.get("guest_acceptance", []):
                check, _ = diagnostic_plan(native, row["request"], definitions)
                config = environment(native, check, checkpoint, root)
                receipt = Path(config["artifact"]["path"]).parent / "receipt.json"
                guest.append(dict(row, build_receipt=str(receipt)))
            result["native_guest_qa"] = guest
        result["native_qa"] = data["rows"]
    protected = {rid for rule in (cfg.get("protected_suite") or {}).get("checks", [])
                 for rid in (rule.get("requirement_ids") or definitions)}
    for rid in definitions:
        proofs = output[rid]["proofs"].values()
        if (not output[rid]["proofs"] or
                (rid in protected and not any(p.get("protected") for p in proofs)) or
                (deferred and plan.get("checks", {}).get(rid) == {"deferred": True}
                 and not any(p.get("criterion_review") or p.get("protected") or p["assertion"].startswith("native:")
                             or p["assertion"].startswith("release:observation:") for p in proofs)) or
                ((definitions[rid].get("native_platforms") or rid in plan.get("guest_acceptance", {}) or any(
                    rid in c["requirements"] for c in (cfg.get("native_qa") or {}).get("checks", [])))
                 and not any(p["assertion"].startswith("native:") for p in proofs))):
            raise ValueError("Missing required verification proof: " + rid)
        output[rid]["proof_aliases"] = {"P" + str(i): key for i, key in enumerate(sorted(output[rid]["proofs"]), 1)}
    if deferred:
        # A previously missing desktop prerequisite is resolved only by the
        # candidate-bound guest evidence validated by add_guest_acceptance.
        resolved = {row["request"]["requirement_id"] for row in result.get("native_guest_qa", [])}
        require_available(plan, resolved=resolved)
    result["readable_evidence"] = indexed_readable_evidence(root, result, decision, publish=publish)
    return result


def indexed_readable_evidence(root, index, decision, *, publish=False):
    """Reuse a supervisor-owned rendering only while its exact inputs remain intact.

    The caller has already revalidated the current candidate, gate, ledger and
    proof receipts. This cache never substitutes for their admission checks.
    """
    provenance = gov.digest([index, decision["cycle_id"], decision["validation"]])
    path = Path(root) / "verification-index" / (provenance + ".json")
    if path.is_file():
        record = json.loads(path.read_text(encoding="utf-8"))
        payload = record.get("payload", {})
        if (record.get("provenance") != provenance or record.get("sha256") != gov.digest(payload)
                or payload.get("provenance") != provenance
                or payload.get("index") != index):
            raise ValueError("Verification index integrity differs")
        if all(Path(name).is_file() and a_sha(Path(name)) == digest
               for name, digest in payload["inputs"].items()):
            return payload["readable_evidence"]
        # Evidence used by a rendering changed. The normal validation above
        # remains authoritative and determines whether it may be rendered again.
    rendered = readable_evidence(index)
    if publish:
        payload = {"provenance": provenance, "index": index,
                   "inputs": {name: a_sha(Path(name)) for name in rendered},
                   "readable_evidence": rendered}
        gov.atomic(path, {"provenance": provenance, "sha256": gov.digest(payload), "payload": payload})
    return rendered


@lru_cache(maxsize=128)
def _render_record(raw, is_json):
    # The bytes themselves key the cache, so changed evidence never reuses a
    # previous rendering. Oversized records are handled without retention.
    try:
        value = json.loads(raw) if is_json else raw
    except ValueError:
        value = raw
    if isinstance(value, dict) and not {"files", "argv", "observation"} <= value.keys():
        value = {k: v for k, v in value.items() if k not in ("files", "source", "bundle")}
    rendered = json.dumps(value, ensure_ascii=False)
    return value if len(rendered) <= 24000 else {"excerpt": rendered[:24000], "truncated": True}


def readable_evidence(index):
    """Collect the already validated records once for the independent reviewer."""
    paths = {Path(path) for path in index.get("guest_session_files", [])}
    if index.get("engineering_record"):
        paths.add(Path(index["engineering_record"]["path"]))
    for entry in index["requirements"].values():
        for proof in entry["proofs"].values():
            for field in ("source", "result", "log"):
                if proof.get(field) and (path := Path(proof[field])).is_file():
                    paths.add(path)
    for row in index.get("native_guest_qa", []):
        paths.add(Path(row["build_receipt"]))
    records = {}
    for path in sorted(paths, key=str):
        if path.suffix.lower() not in (".json", ".py", ".txt", ".md", ".sh", ".log"):
            continue
        raw = path.read_text(encoding="utf-8", errors="replace")
        render = _render_record if len(raw) <= 65536 else _render_record.__wrapped__
        records[str(path)] = render(raw, path.suffix == ".json")
    return records


def normalize_review(criteria, index):
    """Resolve explicit proof aliases without inventing current review citations."""
    for criterion in criteria:
        entry = index["requirements"].get(criterion.get("id"))
        if not entry or criterion.get("status") != "pass":
            continue
        if index.get("version", 0) < 8:
            criterion["evidence"] = sorted(entry["proofs"])
        else:
            aliases = entry.get("proof_aliases", {})
            criterion["evidence"] = [aliases.get(key, key) for key in criterion.get("evidence", [])]
            if not set(criterion["evidence"]) <= entry["proofs"].keys():
                continue
        criterion["assertions"] = sorted({entry["proofs"][key]["assertion"] for key in criterion["evidence"]})


def citation_corrections(criteria, index, ids):
    """Describe citation errors for passing judgments without changing them."""
    if not isinstance(criteria, list) or len(criteria) != len(ids) or {c.get("id") for c in criteria} != set(ids):
        return {}
    corrections = {}
    for criterion in criteria:
        rid = criterion["id"]
        entry = index["requirements"].get(rid, {})
        proofs = entry.get("proofs", {})
        if criterion.get("status") != "pass" or not proofs:
            continue
        # Never ask a reviewer to repair an invalid proof index.
        if any(p.get("checkpoint") != index["checkpoint"] or p.get("gate") != index["gate"]
               or p.get("requirement") != rid or p.get("definition") != entry["definition"]
               or gov.digest(p) != key for key, p in proofs.items()):
            continue
        evidence, assertions = criterion.get("evidence", []), criterion.get("assertions", [])
        expected = {p["assertion"] for p in proofs.values()}
        if (len(evidence) != len(set(evidence)) or set(evidence) != set(proofs)
                or len(assertions) != len(set(assertions)) or set(assertions) != expected):
            aliases = entry.get("proof_aliases", {})
            corrections[rid] = {"proofs": [next((alias for alias, key in aliases.items() if key == proof), proof)
                                           for proof in sorted(proofs)],
                                "assertions": sorted(expected)}
    return corrections


def validate(criteria, index, ids=None):
    """Require exactly the approved proofs for each requested criterion."""
    required = index["requirements"]
    ids = set(required if ids is None else ids)
    if not isinstance(criteria, list) or len(criteria) != len(ids) or {c.get("id") for c in criteria} != ids:
        raise ValueError("Missing, duplicate or unknown final criteria")
    for c in criteria:
        rid = c["id"]
        proofs = required[rid]["proofs"]
        if c.get("status") != "pass":
            raise ValueError("Final criterion is not covered: " + rid + ": " + str(c.get("rationale", "")))
        if not isinstance(c.get("rationale"), str) or len(c["rationale"].strip()) < 20:
            raise ValueError("Insufficient rationale: " + rid)
        evidence = c.get("evidence", [])
        assertions = c.get("assertions", [])
        expected = {p["assertion"] for p in proofs.values()}
        if (not proofs or len(evidence) != len(set(evidence)) or set(evidence) != set(proofs)
                or len(assertions) != len(set(assertions)) or set(assertions) != expected
                or any(p["checkpoint"] != index["checkpoint"] or p["gate"] != index["gate"]
                       or p["requirement"] != rid or p["definition"] != required[rid]["definition"]
                       or gov.digest(p) != key for key, p in proofs.items())):
            raise ValueError("Mismatched or insufficient protected evidence: " + rid)
    return gov.digest([index, sorted(criteria, key=lambda c: c["id"])])
