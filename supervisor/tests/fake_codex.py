"""Local test double for the documented `codex exec` JSONL interface.

This program never calls Codex, a network, a guest, or an external process.
"""
import argparse
import contextlib
import json
import os
from pathlib import Path
import sys
import time
import uuid


@contextlib.contextmanager
def trace_lock(path):
    # Two independent fake workers may write their traces concurrently.
    with Path(str(path) + '.lock').open('a+b') as lock:
        if lock.tell() == 0:
            lock.write(b'0')
            lock.flush()
        lock.seek(0)
        if os.name == 'nt':
            import msvcrt
            msvcrt.locking(lock.fileno(), msvcrt.LK_LOCK, 1)
        else:
            import fcntl
            fcntl.flock(lock.fileno(), fcntl.LOCK_EX)
        try:
            yield
        finally:
            lock.seek(0)
            if os.name == 'nt':
                msvcrt.locking(lock.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                fcntl.flock(lock.fileno(), fcntl.LOCK_UN)


def main():
    parser = argparse.ArgumentParser(add_help=False)
    parser.add_argument("command")
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--sandbox")
    parser.add_argument("--skip-git-repo-check", action="store_true")
    parser.add_argument("-C", dest="root", required=True)
    parser.add_argument("--output-schema", required=True)
    parser.add_argument("--output-last-message", required=True)
    args, rest = parser.parse_known_args()
    assert args.command == "exec" and "-" in rest
    assert args.json
    assert not any(arg in ("resume", "fork") for arg in sys.argv[1:])
    prompt = sys.stdin.read()
    role = prompt.split("ROLE: ", 1)[1].splitlines()[0].strip()
    packet = json.loads(prompt.split("BEGIN_PACKET\n", 1)[1].split("\nEND_PACKET", 1)[0])
    control_path = os.environ.get("FAKE_CODEX_CONTROL")
    control = json.loads(Path(control_path).read_text(encoding="utf-8")) if control_path else {}
    trace_path = os.environ.get("FAKE_CODEX_TRACE")
    thread = "fake-duplicate" if control.get("bad_kind") == "duplicate_thread" else str(uuid.uuid4())
    if role == "plan" and control.get("plan_thread_id"):
        thread = control["plan_thread_id"]
    if role in ("research", "review") and control.get("shared_worker_thread_id"):
        thread = control["shared_worker_thread_id"]
    if trace_path:
        with trace_lock(trace_path), Path(trace_path).open("a", encoding="utf-8") as trace:
            trace.write(json.dumps({"role": role, "thread_id": thread, "pid": os.getpid(), "at": time.time(), "prompt": prompt,
                                    "args": sys.argv[1:]}) + "\n")
    if not (control.get("bad_phase") == role and control.get("bad_kind") == "missing_thread"):
        print(json.dumps({"type": "thread.started", "thread_id": thread}), flush=True)
    if control.get("bad_phase") == role and control.get("bad_kind") == "malformed_event":
        print("{invalid event", flush=True)
    print(json.dumps({"type": "turn.started"}), flush=True)
    print(json.dumps({"type": "item.completed", "item": {"type": "agent_message",
                      "text": "transient-private-marker-" + thread}}), flush=True)
    if control.get("sleep_phase") == role or role in control.get("sleep_phases", []):
        time.sleep(control.get("sleep_seconds", 30))
    if control.get("bad_phase") == role and control.get("bad_kind") == "exit":
        print(json.dumps({"type": "turn.failed"}), flush=True)
        return 7

    task = packet.get("task") or {}
    reading_fixture = task.get("id", "").startswith("TASK-")
    engineer_changes = []
    if role == "oversight_qa":
        context = json.loads(Path(packet["prior"]["citation_index"]).read_text(encoding="utf-8"))
        criteria = []
        for rid in packet["prior"].get("criterion_ids", []):
            proofs = context["coverage"]["requirements"][rid]["proofs"]
            criteria.append({"id": rid, "status": "pass",
                "rationale": "The mapped deterministic fixture check verifies the requested behavior.",
                "assertions": sorted({p["assertion"] for p in proofs.values()}), "evidence": sorted(proofs)})
        result = {"status": "pass", "context_sha256": packet["prior"]["context_sha256"],
                  "findings": control.get("oversight_findings", []), "criteria": criteria,
                  "expansions": control.get("oversight_expansions", []), "probes": control.get("oversight_probes", []),
                  "native_requests": control.get("oversight_native_requests", []),
                  "guest_requests": control.get("oversight_guest_requests", [])}
    elif role == "policy_propose":
        result = {"request_id": packet["request_id"], "changes": [{"setting": "context_mode", "value": "compact"}],
                  "rationale": "Reduce repeated context", "evidence": [e["id"] for e in packet["evidence"][:2]],
                  "metric": "packet_bytes"}
    elif role == "policy_critic":
        result = {"request_id": packet["request_id"], "verdict": "review",
                  "alternative": "Failures may reflect missing evidence",
                  "benefit": "Reduce repeated context", "risk": "Context compression can hide detail"}
    elif role == "plan":
        ready = packet["project"]["ready_tasks"]
        task = ready[0]
        result = {"task_id": task["id"], "hypothesis": "plan " + task["id"] + " " + thread}
    elif role == "research":
        result = {"sources": [{"path": "reading_list.py" if reading_fixture else "calc.py", "observation": "The implementation is local."}],
                  "recommendation": "Check the targeted arithmetic regression."}
    elif role == "review":
        result = {"findings": []} if task.get("verification_only") else {"findings": [{"id": "F-" + task["id"], "severity": "high",
                   "location": "reading_list.py" if reading_fixture else "calc.py", "expected": "arithmetic result",
                   "actual": "incorrect result", "repro": "run targeted regression",
                   "scope": "reading_list.py" if reading_fixture else "calc.py"}]}
        result["discoveries"] = []
        if packet.get("prior", {}).get("behavior_redesign"):
            for finding in result["findings"]:
                finding["cause"] = "localized"
    elif role == "synthesize":
        findings = packet.get("prior", {}).get("findings", [])
        result = {"task_id": task["id"], "action": "repair" if findings else "verify",
                  "finding_ids": [f["id"] for f in findings],
                  "hypothesis": "Check the arithmetic operator", "rationale": "The tester and source agree.", "design": None}
    elif role in ("integration", "break-fix") and task["id"] in control.get("fixture_edits", {}):
        edit = control["fixture_edits"][task["id"]]
        source = Path(args.root) / edit["file"]
        before = source.read_text(encoding="utf-8")
        after = before.replace(edit["old"], edit["new"])
        source.write_text(after, encoding="utf-8")
        if before != after:
            engineer_changes.append(edit["file"])
        result = {"changes": [source.name], "tests": ["Run controlled checks"],
                  "hypothesis": "Implement " + task["id"], "discoveries": []}
    elif role in ("integration", "break-fix") and control.get("benchmark_solutions"):
        solution = control["benchmark_solutions"][task["id"]]
        source = Path(args.root) / solution["file"]
        with source.open("a", encoding="utf-8") as stream:
            stream.write("\n" + solution["code"] + "\n")
        engineer_changes.append(solution["file"])
        result = {"changes": [source.name], "tests": ["Run the reporting pipeline checks"],
                  "hypothesis": "Implement " + task["id"], "discoveries": []}
    elif role in ("integration", "break-fix"):
        source = Path(args.root) / ("reading_list.py" if reading_fixture else
                                    "other.py" if task["id"] == "T-OTHER" else "calc.py")
        text = source.read_text(encoding="utf-8")
        before = text
        if control.get("repair_fail"):
            text += "\n# unsuccessful " + thread + "\n"
        elif reading_fixture:
            if task["id"] == "TASK-1" and "def remove(" not in text:
                text += ("\n    def remove(self, title):\n"
                         "        if title not in self._titles: return False\n"
                         "        self._titles.remove(title)\n        return True\n")
        elif task["id"] == "T-ADD":
            text = text.replace("return a - b", "return a + b")
        elif task["id"] == "T-MUL":
            text = text.replace("return a + b  # multiply", "return a * b  # multiply")
        elif task["id"] == "T-OTHER":
            text = text.replace("return 1", "return 2")
        else:
            text += "\n# linked repair " + thread + "\n"
        if not task.get("verification_only"):
            source.write_text(text, encoding="utf-8")
            if text != before:
                engineer_changes.append(source.name)
        result = {"changes": [source.name], "tests": ["arithmetic checks"],
                  "hypothesis": "fix " + thread, "discoveries": []}
    elif role == "routed_qa":
        prior = packet["prior"]
        if "requirements" not in prior:
            requirements = json.loads(Path(prior["requirements_index"]).read_text(encoding="utf-8"))
            catalog = json.loads(Path(prior["citation_index"]).read_text(encoding="utf-8"))
            prior["requirements"] = requirements
            evidence = {rid: list(dict.fromkeys(path for proof in proofs for path in
                        [*proof["assertions"][:1], *proof["results"][:1]]))
                        for rid, proofs in catalog["criterion_proofs"].items()}
        else:
            evidence = {}
        fail = (control.get("routed_fail") or control.get("canonical_fail")) and task["id"] == "T-ADD"
        findings = ([{"basis": "canonical" if control.get("canonical_fail") else "candidate", "summary": "Arithmetic defect", "evidence": [prior["checks"]["test_commands"]["path"]],
                      "scope": ["calc.py"], "criteria": ["Repair reported arithmetic defect"],
                      "requirement_ids": list(prior["requirements"]), "cause": "localized"}] if fail else [])
        result = {"status": "fail" if fail else "pass", "findings": findings, "local_requests": [],
                  "evidence_sha256": "wrong" if control.get("false_evidence") else prior["evidence_sha256"],
                  "criteria": [{"id": rid, "status": "fail" if fail else "pass",
                                "evidence": evidence.get(rid, [prior["checks"]["test_commands"]["path"]]),
                                "rationale": "Inspected fixture assertions and observed candidate results."} for rid in prior["requirements"]]}
    elif role == "repair":
        source = Path(args.root) / "calc.py"
        text = source.read_text(encoding="utf-8")
        fail = control.get("repair_fail")
        fail = fail is True or (isinstance(fail, list) and task["id"] in fail)
        if fail:
            text += "\n# unsuccessful attempt " + thread + "\n"
        elif task["id"] == "T-ADD":
            text = text.replace("return a - b", "return a + b")
        elif task["id"] == "T-MUL":
            text = text.replace("return a + b  # multiply", "return a * b  # multiply")
        source.write_text(text, encoding="utf-8")
        result = {"finding_ids": ["F-" + task["id"]], "changes": ["updated calc.py"],
                  "tests": ["targeted arithmetic regression"],
                  "hypothesis": "hypothesis " + thread if fail else "fix " + task["id"]}
    elif role in ("preflight", "integrate", "verify", "close"):
        result = {"verdict": "accept", "finding_ids": packet.get("prior", {}).get("finding_ids", []),
                  "rationale": "independently reviewed the changed source and validation"}
        if role == "preflight":
            manifest = json.loads(Path(packet["prior"]["changes"]).read_text(encoding="utf-8"))
            result["scope_map"] = [{"path": item["path"], "finding_ids": result["finding_ids"],
                                    "reason": "Fixture change addresses the assigned arithmetic finding"}
                                   for item in manifest["files"]]
    else:
        raise AssertionError("unexpected role " + role)

    if role in ("integration", "break-fix") and task.get("requirement_ids"):
        result["requirement_dispositions"] = [
            {"id": rid, "status": "implemented" if engineer_changes else "already_satisfied",
             "files": engineer_changes, "verification": result["tests"], "references": [],
             "rationale": "Fixture implementation submitted for independent verification."}
            for rid in task["requirement_ids"]
        ]

    if control.get("same_hypothesis") and role in ("plan", "repair"):
        result["hypothesis"] = "repeat identical hypothesis"

    if control.get("mutate_phase") == role:
        path = Path(args.root) / control.get("mutate_file", "calc.py")
        with path.open("a", encoding="utf-8") as stream:
            stream.write("\n# unexpected source mutation\n")
    if control.get("scope_violation") == role:
        (Path(args.root) / "outside.txt").write_text("unauthorized", encoding="utf-8")

    if control.get("bad_phase") == role:
        kind = control.get("bad_kind")
        if kind == "unlisted_source" and role == "research":
            result["sources"][0]["path"] = str(Path(__file__).resolve())
        if kind == "wrong_task" and role == "synthesize":
            result["task_id"] = "T-OTHER"
        if kind == "defer" and role == "synthesize":
            result["action"] = "defer"
        if kind == "reject" and "verdict" in result:
            result["verdict"] = "reject"
        if kind == "invalid_json":
            Path(args.output_last_message).write_text("{broken", encoding="utf-8")
            print(json.dumps({"type": "turn.completed"}), flush=True)
            return 0
        if kind == "duplicate_key" and role == "plan":
            Path(args.output_last_message).write_text(
                '{"task_id":"T-ADD","task_id":"T-MUL","hypothesis":"ambiguous"}', encoding="utf-8")
            print(json.dumps({"type": "turn.completed"}), flush=True)
            return 0
        if kind == "duplicate_finding" and role == "review":
            result["findings"] *= 2
        if kind == "wrong_ids" and "finding_ids" in result:
            result["finding_ids"] = ["F-OTHER"]
        if kind == "extra_field":
            result["unexpected"] = True
    if "binding" in packet:
        result["binding"] = packet["binding"]
    Path(args.output_last_message).write_text(json.dumps(result), encoding="utf-8")
    if not (control.get("bad_phase") == role and control.get("bad_kind") == "missing_complete"):
        print(json.dumps({"type": "turn.completed", "usage": {"input_tokens": 10}}), flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
