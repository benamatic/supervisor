"""Read-only troubleshooting. Only the independent observer runs a corrected check."""
from supervisor import department_prompts, governance, project_contract
from supervisor.desktop_tools import normalize_step


def repair(assignment, runtime, row, plan, original, error):
    calls = getattr(runtime, "_assisted_calls", 0)
    if calls >= 4:
        raise ValueError("QA script repair limit reached")
    runtime._assisted_calls = calls + 1
    packet = {"criterion": row, "behavior": plan, "diagnostic": error[:800],
              "original_steps": original, "tools": getattr(runtime, "_desktop_catalogue", {}).get("controls", {})}
    reply = runtime.invoke("qa", "qa_assisted", department_prompts.for_call(runtime, "qa_troubleshoot"), packet)
    project_contract.validate_message("qa_assisted", reply)
    binding = dict(criterion=row["id"], target=row["target_key"], trigger=error[:300],
                   run=assignment.get("assignment_id"), candidate=assignment.get("candidate_manifest_sha256"),
                   model=getattr(runtime, "repair_model", "Blocker recovery"))
    path = runtime.cycle / "evidence" / ("assisted-" + governance.digest(binding)[:24] + ".json")
    governance.atomic(path, dict(binding=binding, status=reply["diagnosis"], history=[reply]))
    if not reply["steps"]:
        raise ValueError(reply["diagnosis"][:400])
    corrected = [normalize_step(step) for step in reply["steps"]]
    # A full script can lose its terminal assertion when an intermediate read is added.
    # Restore it only for an otherwise identical sequence of inputs.
    def inputs(steps):
        return [s for s in steps if s["verb"] != "expect"]
    if (original and original[-1]["verb"] == "expect" and corrected[-1]["verb"] != "expect"
            and inputs(original) == inputs(corrected) and len(corrected) < 24):
        corrected.append(original[-1])
    return corrected
