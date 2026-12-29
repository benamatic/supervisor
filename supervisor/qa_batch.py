"""Plan compatible desktop checks together. Each measurement keeps its own receipt."""
from contextlib import ExitStack
from pathlib import Path

from supervisor import department_prompts, functional_qa as qa, governance, project_contract, qa_activity

MAX_CASES = 8
ERRORS = (ValueError, OSError, RuntimeError, KeyError, TypeError)


def groups(pairs):
    """Only one assignment/candidate enters here. Keep target environments separate."""
    buckets = {}
    for row, plan in pairs:
        buckets.setdefault(row["target"]["platform"], []).append((row, plan))
    for bucket in buckets.values():
        for start in range(0, len(bucket), MAX_CASES):
            yield bucket[start:start + MAX_CASES]


def programs(runtime, packet, pairs):
    prompt = department_prompts.for_call(runtime, "qa_interaction")
    if len(pairs) == 1:
        return [runtime.invoke("qa", "qa_interaction", prompt, packet)]
    cases = [dict(case_id=f"case-{i}", criterion=row, behavior=plan)
             for i, (row, plan) in enumerate(pairs)]
    common = {k: v for k, v in packet.items() if k not in ("criterion", "behavior")}
    request = dict(common, cases=cases)
    prompt += """
Return one independent script per supplied case_id in one response. Apply the
instructions to each case separately. Each starts from the initial candidate.
Never use a previous case's state, share verdicts or change expected effects.
Supervisor owns provisioning, replay, evidence collection and repair routing.
For missing capabilities state the exact missing observation. Do not provision,
debug infrastructure, propose patches or issue verdicts."""
    response = runtime.invoke("qa", "qa_batch", prompt, request)
    project_contract.validate_message("qa_batch", response)
    # Never replay an ambiguous script. Retain other explicitly bound cases.
    selected = []
    for case in cases:
        matches = [r["program"] for r in response["cases"] if r["case_id"] == case["case_id"]]
        selected.append(matches[0] if len(matches) == 1 else dict(
            requires_interaction=False, steps=[], coverage="explore",
            reason="Batch response omitted or duplicated " + case["case_id"]))
    return selected


def _prepare_batch(runtime, batch, results):
    if runtime.operator_stop():
        raise RuntimeError("QA interrupted by operator")
    rows = [row for row, _ in batch]
    keys = [qa._target_key(row) for row in rows]
    if len(set(keys)) != len(keys) or set(keys).intersection(results):
        raise ValueError("Repeated desktop criterion and target")
    return rows, keys


def execute(assignment, runtime, pairs):
    from supervisor import final_qa
    results = {}
    unavailable = {}
    for batch in groups(pairs):
        rows, keys = _prepare_batch(runtime, batch, results)
        platform = rows[0]["target"]["platform"]
        if platform in unavailable:
            for key, row in zip(keys, rows):
                results[key] = final_qa.unavailable(row, unavailable[platform])
                qa_activity.note(runtime, "missing", [row], detail=unavailable[platform])
            continue
        qa_activity.note(runtime, "plan", rows, detail=f"Desktop group of {len(rows)}")
        stage = "readiness"
        try:
            with ExitStack() as stack:
                packet, prepared = final_qa.prepare_desktop(assignment, runtime, *batch[0], stack)
                discovery = packet.get("tools", {}).get("guest_ui", {})
                if discovery.get("window", "").startswith("blocked:"):
                    raise ValueError("Guest application unavailable: " + discovery["window"][:120])
                if runtime.should_stop():
                    raise TimeoutError("Stopped before desktop planning")
                stage = "planning"
                try:
                    selected = programs(runtime, packet, batch)
                except ERRORS as exc:
                    if runtime.should_stop() or not qa_activity.enabled(runtime.config):
                        raise
                    selected = [dict(requires_interaction=False, steps=[], coverage="explore",
                                     reason="Interaction planning failed: " + str(exc)[:300]) for _ in batch]
                for index, ((row, plan), program) in enumerate(zip(batch, selected, strict=True)):
                    if runtime.operator_stop():
                        raise RuntimeError("QA interrupted by operator")
                    stage = "execution"
                    qa_activity.note(runtime, "test", [row])
                    try:
                        if runtime.should_stop():
                            raise TimeoutError("Stopped before desktop execution")
                        with ExitStack() as case:
                            result = final_qa.run_program(
                                assignment, runtime, row, plan, case if index else stack,
                                None if index else prepared, program)
                        if qa._target_key(result) != keys[index]:
                            raise ValueError("Desktop result does not match assigned case")
                        results[keys[index]] = result
                    except ERRORS as exc:
                        results[keys[index]] = final_qa.unavailable(row, str(exc))
                    if not index:
                        stage = "cleanup"
                        stack.close()
                    stage = "complete"
        except ERRORS as exc:
            if runtime.operator_stop():
                raise RuntimeError("QA interrupted by operator") from exc
            if stage in ("readiness", "cleanup"):
                unavailable[platform] = f"{stage}: {exc}"
            for key, row in zip(keys, rows):
                if key not in results or stage == "cleanup":
                    results[key] = final_qa.unavailable(row, f"{stage}: {exc}")
        for key, row in zip(keys, rows):
            if results[key]["status"] == "blocked":
                qa_activity.note(runtime, "missing", [row], detail=results[key]["observed"])
            else:
                qa_activity.note(runtime, "done", [row])
    return results


def checkpoints(refs, runtime):
    """Index measured assertions, including unexecuted steps after a divergence."""
    entries = []
    for ref in refs:
        receipt = qa.evidence.verify_receipt(ref, runtime)
        if "dynamic_desktop" not in receipt["assertion_request"]:
            continue
        for trial, native in enumerate(receipt["native_refs"], 1):
            run, = project_contract.read_json(native["path"])["results"]
            readings = run["receipt"]["visual_results"]
            for index, action in enumerate(receipt["actions"]):
                if action["operation"] != "assert":
                    continue
                reading = readings[index] if index < len(readings) else None
                status = "not_run" if reading is None else (
                    "matched" if reading.get("passed") is True else "mismatch")
                entries.append(dict(trial=trial, step=index+1, expected=action["expected"],
                    operator=action["operator"], status=status,
                    screenshot=(reading or {}).get("screenshot_sha256")))
    return entries


def report(assignment, runtime, rows, results, start_calls):
    """Post-review index only. Never used as proof or as a promotion decision."""
    cases = []
    for row, _ in rows:
        result = results[qa._target_key(row)]
        refs = [ref for obs in result["observations"] for ref in obs["evidence_refs"]]
        cases.append(dict(id=row["id"], target_key=row["target_key"], status=result["status"],
                          checkpoints=checkpoints(refs, runtime),
                          reason=result["observed"][:800],
                          evidence=refs))
    repairs = getattr(runtime, "_assisted_calls", 0)
    governance.atomic(Path(runtime.cycle)/"evidence"/"desktop-batch.json",
        dict(assignment=assignment["assignment_id"], candidate=assignment["candidate_manifest_sha256"],
             cases=cases, assisted_invocations=repairs,
             planner_and_review_invocations=max(0, getattr(runtime,"calls",0)-start_calls-repairs)))

def observe_sequence(tools, cases):
    """Independent observations on one disposable lease, never a promotion receipt.

    Each case starts at the previous checkpoint. Skip dependent actions after
    uncertainty. Only read-only expectations are polled. Inputs execute once.
    """
    import time
    from native_qa.build import sha
    from supervisor.desktop_tools import StaleFrame, compile_steps
    if not 1 <= len(cases) <= MAX_CASES or len({c["id"] for c in cases}) != len(cases):
        raise ValueError("Invalid or duplicate checkpoint")
    steps = [s for c in cases for s in c["steps"]]
    compile_steps(steps)
    for case in cases:
        compile_steps(case["steps"])
    results = []
    stopped = None
    for case in cases:
        row = dict(id=case["id"], status="blocked", observations=[], reason="")
        results.append(row)
        if stopped:
            row["reason"] = "Prerequisite unresolved: " + stopped
            continue
        try:
            for step in case["steps"]:
                tools.guard()
                if step["verb"] != "expect":
                    # Only a pre-dispatch frame mismatch can be re-observed.
                    # An interrupted send must never be issued twice.
                    for sample in range(3):
                        try:
                            tools.input(tools.observe(detail=True), step)
                            break
                        except StaleFrame:
                            if sample == 2:
                                raise
                            time.sleep(.25)
                    continue
                until = time.monotonic() + 12
                while True:
                    screen = tools.observe()
                    path = Path(screen["screenshot_path"])
                    if sha(path) != screen["screenshot_sha256"]:
                        raise ValueError("Capture hash mismatch")
                    expected = step["value"]
                    observed = screen["text"]
                    conflict = case.get("contradiction") if step is case["steps"][-1] else None
                    if expected in observed or time.monotonic() >= until:
                        break
                    time.sleep(.25)
                row["observations"].append(dict(expected=expected, actual=observed[:4096],
                    screenshot_sha256=screen["screenshot_sha256"], screenshot_path=str(path)))
                if conflict and conflict in observed:
                    if expected in observed:
                        raise ValueError("Conflicting visible states")
                    row.update(status="failed", reason=f"Expected {expected!r}. Observed {conflict!r}")
                    stopped = case["id"]
                    break
                if expected not in observed:
                    raise ValueError("Expected text was not reliably observed: " + expected[:120])
            else:
                row.update(status="passed", reason="All checkpoint expectations observed")
        except ERRORS as exc:
            row["reason"] = str(exc)[:500]
            stopped = case["id"]
    return results
