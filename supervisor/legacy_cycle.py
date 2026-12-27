"""Compatibility execution for legacy fixture workflows."""

def run_cycle(a, cfg, state, root, cycle_dir, base, packet, should_stop):
    import routed
    if routed.enabled(cfg):
        return routed.run(a, cfg, state, root, cycle_dir, base, packet, should_stop)
    stage = cycle_dir / "stage"
    a.make_stage(cfg, base, stage, cycle_dir, should_stop)
    stage_cfg = a.stage_config(cfg, stage, base)
    project = a.bounded_packet(packet, int(cfg.get("max_packet_bytes", 16000)) - 1500)
    def env(phase, target, task=None, prior=None, project_info=None):
        return {"phase": phase, "cycle_id": cycle_dir.name, "stage_root": str(stage),
                "identity": a.identity(target), "task": task, "prior": prior or {},
                "project": project_info or {"references": project["references"], "objective": project["objective"]}}

    a.check_reference_revisions(cfg, cycle_dir, should_stop, "before")
    plan = a.invoke(cfg, state, root, cycle_dir, "plan",
                  env("plan", base, project_info=project), stage, should_stop)
    a.check_unchanged(stage_cfg, base)
    matches = [t for t in project["ready_tasks"] if t["id"] == plan["task_id"]]
    if len(matches) != 1:
        raise a.AgencyError("Coordinator selected a task outside the offered queue")
    task = matches[0]
    state["active"]["task_id"] = task["id"]
    selected_policy = state["active"]["policy"]
    bound = a.gov.contract(task, a.identity(base), state["active"]["run_id"], cycle_dir.name,
                         policy=selected_policy["version"],
                         resources=["stage", "independent_validation", "read_only_references"], limits={
                             "phase_seconds": selected_policy["settings"]["phase_seconds"],
                             "repair_attempts": selected_policy["settings"]["repair_limit"]})
    state["active"]["contract"] = bound
    a.write_json(cycle_dir / "task-contract.json", bound)
    a.gov.transition(root, bound, None, "assigned", "Coordinator selected authorized task")
    a.gov.transition(root, bound, "assigned", "executing", "Starting independent investigation")
    a.write_json(root / "state.json", state)
    attempts = state["attempts"].get(task["id"], [])[-3:]
    prior = {"hypothesis": plan["hypothesis"], "attempts": [
        {k: a.get(k) for k in ("hypothesis", "source_id", "tree_id", "cycle_id", "outcome", "reason")} for a in attempts]}
    previous_qa = a.previous_failed_qa(root, state, task["id"], base)
    if previous_qa:
        prior["previous_qa"] = str(previous_qa)
    # Both workers only read the same immutable stage. Neither receives the
    # other's conclusions. A failure or stop cancels the other owned process.
    cancelled = a.threading.Event()
    def investigation_stop():
        return cancelled.is_set() or should_stop()

    state["active"]["phase"] = "investigate"
    state["active"]["workers"] = ["research", "review"]
    a.write_json(root / "state.json", state)
    findings_by_role = {}
    try:
        with a.ThreadPoolExecutor(max_workers=2, thread_name_prefix="investigation") as pool:
            pending = {pool.submit(a.invoke, cfg, state, root, cycle_dir, role,
                                   env(role, base, task, prior), stage, investigation_stop,
                                   track_phase=False): role for role in ("research", "review")}
            try:
                remaining = set(pending)
                while remaining:
                    # A bounded wait lets Windows deliver SIGINT to the main
                    # thread while both worker processes are still running.
                    done, remaining = a.wait(remaining, timeout=.1, return_when=a.FIRST_COMPLETED)
                    if should_stop():
                        raise a.Interrupted("Control requested")
                    for future in done:
                        findings_by_role[pending[future]] = future.result()
            except BaseException:
                cancelled.set()
                raise
    finally:
        state["active"].pop("workers", None)
        a.write_json(root / "state.json", state)
    research, review = findings_by_role["research"], findings_by_role["review"]
    a.check_unchanged(stage_cfg, base)
    a.check_reference_revisions(cfg, cycle_dir, should_stop, "after")
    a.record_research(research, stage, task, project["references"], cycle_dir, cfg)
    findings = review["findings"]
    ids = a.unique_ids(findings, "id")
    for item in review["discoveries"]:
        evidence = []
        for name in item["evidence"]:
            path = a.safe_path(stage, name)
            if not path.is_file():
                raise a.AgencyError("Discovery evidence is missing")
            evidence.append({"path": name, "sha256": a.sha_file(path)})
        for name in item["proposed_scope"]:
            a.safe_relative(name.rstrip("/"))
        a.gov.discovery(root, bound, {"summary": item["summary"], "evidence": evidence,
                                    "proposed_scope": item["proposed_scope"]})
    if not findings and not task.get("verification_only"):
        raise a.Rejected("Review found no supported issue or verification-only task", block=True)
    synthesis = a.invoke(cfg, state, root, cycle_dir, "synthesize",
                       env("synthesize", base, task, dict(prior, research=research, findings=findings)),
                       stage, should_stop)
    a.check_unchanged(stage_cfg, base)
    if (synthesis["task_id"] != task["id"] or len(synthesis["finding_ids"]) != len(set(synthesis["finding_ids"]))
            or set(synthesis["finding_ids"]) != set(ids)):
        raise a.AgencyError("Coordinator synthesis does not match the selected task and findings")
    if synthesis["action"] == "defer":
        raise a.Rejected("Coordinator deferred the task: " + synthesis["rationale"], block=True)
    if ((synthesis["action"] == "repair" and not findings)
            or (synthesis["action"] == "verify" and (findings or not task.get("verification_only")))):
        raise a.AgencyError("Coordinator synthesis selected an unsupported action")
    prior = dict(prior, research=research, findings=findings, synthesis=synthesis)
    attempt = None
    target = base
    if synthesis["action"] == "repair":
        repair = a.invoke(cfg, state, root, cycle_dir, "repair",
                        env("repair", base, task, prior), stage, should_stop)
        if len(repair["finding_ids"]) != len(set(repair["finding_ids"])) or set(repair["finding_ids"]) != set(ids):
            raise a.AgencyError("Repair finding IDs do not match the assignment")
        if not repair["changes"] or not repair["tests"]:
            raise a.AgencyError("Repair must describe changes and tests")
        target = a.snapshot(stage_cfg)
        rows = a.change_manifest(cfg, cycle_dir, base, target, stage, task)
        if not rows:
            raise a.Rejected("Repair made no scoped change", block=True)
        hyp = " ".join(repair["hypothesis"].lower().split())
        if any(" ".join(a.get("hypothesis", "").lower().split()) == hyp
               or a.get("tree_id") == target["tree_id"] for a in attempts):
            raise a.Rejected("Repeated repair hypothesis or source; fresh investigation required", block=True)
        attempt = {"hypothesis": repair["hypothesis"], "source_id": target["source_id"],
                   "tree_id": target["tree_id"], "cycle_id": cycle_dir.name}
    else:
        a.write_json(cycle_dir / "changes.json", {"base": a.identity(base), "target": a.identity(base), "files": []})
        (cycle_dir / "changes.patch").write_text("", encoding="utf-8")
    a.write_json(cycle_dir / "target.json", a.identity(target))
    a.gov.transition(root, bound, "executing", "validating", "Staged candidate ready for independent review",
                   candidate=a.identity(target))
    def verify(phase, evidence, proof=None, earlier=None):
        context = {"findings": findings, "finding_ids": ids,
                   "changes": str(cycle_dir / "changes.json"), "diff": str(cycle_dir / "changes.patch"),
                   "base_identity": a.identity(base), "evidence": evidence}
        if phase in ("verify", "qa", "close"):
            for key, filename in (("validation", "validation_commands.json"), ("tests", "test_commands.json"),
                                  ("qa_decision", "qa-decision.json")):
                path = cycle_dir / "evidence" / filename
                if path.is_file():
                    context[key] = str(path)
        if earlier:
            context["prior_review"] = str(cycle_dir / f"{earlier}.result.json")
        if phase == "preflight":
            context["synthesis"] = synthesis
            context["research"] = str(cycle_dir / "research-sources.json")
        if proof:
            context["candidate_proof"] = proof["proof_path"]
        if proof:
            reviewer_target = dict(target, candidate_id=proof["candidate_id"])
        elif phase in ("preflight", "integrate"):
            reviewer_target = dict(target, candidate_id="unbuilt-" + target["tree_id"][:16])
        else:
            reviewer_target = target
        result = a.invoke(cfg, state, root, cycle_dir, phase, env(phase, reviewer_target, task, context), stage, should_stop)
        a.check_unchanged(stage_cfg, target)
        if phase == "preflight":
            changes = a.load_json(cycle_dir / "changes.json")["files"]
            expected = {r["path"] for r in changes}
            mapping = result["scope_map"]
            if (len(mapping) != len(expected) or {r["path"] for r in mapping} != expected
                    or any(not r["reason"].strip() or not r["finding_ids"]
                           or not set(r["finding_ids"]) <= set(ids) for r in mapping)):
                raise a.Rejected("Independent scope mapping is incomplete or unrelated", attempt=attempt, block=True)
            a.write_json(cycle_dir / "scope-review.json", {"target": a.identity(target), "review": mapping,
                       "verdict": result["verdict"], "rationale": result["rationale"]})
        if phase == "qa":
            if len(result["finding_ids"]) != len(set(result["finding_ids"])) or set(result["finding_ids"]) != set(ids):
                raise a.AgencyError("QA finding IDs differ from the task")
            return result
        return a.check_verdict(result, ids, phase)

    if not verify("preflight", "Review the exact staged changes and scope before building or testing."):
        raise a.Rejected("Independent code review rejected the candidate", attempt=attempt, block=attempt is None)
    if not verify("integrate", "Decide whether the reviewed changes may enter configured validation.", earlier="preflight"):
        raise a.Rejected("Coordinator rejected the reviewed change", attempt=attempt, block=attempt is None)
    generic_qa = cfg["mode"] == "project"
    validation, proof = {}, None
    results, _ = a.run_checks(cfg, state, root, cycle_dir, stage_cfg, target, base, task, should_stop,
                            "validation_commands", isolated=generic_qa)
    validation["validation_commands"] = {"exit_codes": [r["exit_code"] for r in results],
        "evidence_path": str(cycle_dir / "evidence" / "validation_commands.json")}
    failed = any(r["exit_code"] or r.get("worker_error") for r in results)
    if generic_qa:
        if not failed:
            results, _ = a.run_checks(cfg, state, root, cycle_dir, stage_cfg, target, base, task, should_stop,
                                    "test_commands", isolated=True)
            failed = not results or any(r["exit_code"] or r.get("worker_error") for r in results)
        else:
            results = []
            a.write_json(cycle_dir / "evidence" / "test_commands.json", {
                "source_id": target["source_id"], "tree_id": target["tree_id"],
                "task_id": task["id"], "results": results})
        validation["test_commands"] = {"exit_codes": [r["exit_code"] for r in results],
            "evidence_path": str(cycle_dir / "evidence" / "test_commands.json")}
        qa_candidate = a.identity(target)
        assessment = verify("qa", "Independently assess the recorded project checks against every task criterion.",
                            proof, "integrate")
        status = a.qa_disposition(assessment["status"], failed, results)
        reports = {name: dict(record, sha256=a.sha_file(a.Path(record["evidence_path"])))
                   for name, record in validation.items()}
        for report in reports.values():
            for check in a.load_json(a.Path(report["evidence_path"]))["results"]:
                for key in ("stdout", "stderr", "worker_record", "worker_log"):
                    if key in check and a.sha_file(a.Path(check[key])) != check[key + "_sha256"]:
                        raise a.AgencyError("Independent QA evidence changed")
        qa_path = cycle_dir / "evidence" / "qa-decision.json"
        a.write_json(qa_path, {"version": 1, "task_id": task["id"], "candidate": qa_candidate,
            "criteria": task["criteria"], "status": status, "rationale": assessment["rationale"], "checks": reports,
            "assessment": {"path": str(cycle_dir / "qa.result.json"),
                           "sha256": a.sha_file(cycle_dir / "qa.result.json")}})
        validation["independent_qa"] = {"evidence_path": str(qa_path), "sha256": a.sha_file(qa_path)}
        if status != "pass":
            raise a.Rejected("Independent QA " + status + ": " + assessment["rationale"] + " (" + str(qa_path) + ")",
                           attempt=attempt, block=status == "blocked" or (attempt is None and previous_qa is not None))
        prior_phase = "qa"
    else:
        if failed:
            raise a.Rejected("Independent validation failed", attempt=attempt, block=attempt is None)
        if cfg.get("test_commands"):
            results = a.run_fixture_checks(cfg, state, root, cycle_dir, stage_cfg, target, base, task, should_stop)
            if not results or any(r["exit_code"] for r in results):
                raise a.Rejected("Independent candidate tests failed", attempt=attempt, block=attempt is None)
            validation["test_commands"] = {"exit_codes": [r["exit_code"] for r in results],
                "evidence_path": str(cycle_dir / "evidence" / "test_commands.json")}
        if not verify("verify", "Inspect the independent test evidence.", proof, "integrate"):
            raise a.Rejected("Independent final review rejected the candidate", attempt=attempt, block=attempt is None)
        prior_phase = "verify"
    if not verify("close", "Decide whether the independently verified candidate is ready for scoped promotion.",
                  proof, prior_phase):
        raise a.Rejected("Final coordinator rejected the candidate", attempt=attempt, block=attempt is None)
    a.gov.admission(expected=a.identity(target), observed=a.identity(a.snapshot(stage_cfg)),
                  scoped=True, reviewed=True, validated=True, stopped=should_stop())
    if should_stop():
        raise a.Interrupted("Stopped before promotion")
    checkpoint = a.promote(cfg, state, root, cycle_dir, base, target, stage, task, proof, should_stop)
    return {"task_id": task["id"], "test_id": task.get("test_id") or task["id"],
            "outcome": "accepted", "cycle_id": cycle_dir.name, "validation": validation,
            "checkpoint": checkpoint, "proof_path": proof["proof_path"] if proof else "",
            "attempt": attempt, "task_signature": a.task_signature(task)}


