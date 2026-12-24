"""Compare QA policies on a disposable reporting pipeline using a deterministic model double."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "supervisor/tests"), str(ROOT / "supervisor")]
from governance import read_events
from fixture import create_fixture

# Each feature has an independently executed assertion. Later checks retain the
# earlier floor, including the cross-feature report.
FEATURES = [
    ("parse", "Parse JSON lines", "def parse(lines):\n    import json\n    return [json.loads(x) for x in lines if x.strip()]",
     """assert p.parse(['{"n":2}', '']) == [{'n': 2}]"""),
    ("normalize", "Normalize item names", "def normalize(rows):\n    return [dict(r, item=r['item'].strip().lower()) for r in rows]",
     "assert p.normalize([{'item':' A '}]) == [{'item':'a'}]"),
    ("filter_rows", "Exclude cancelled rows", "def filter_rows(rows):\n    return [r for r in rows if not r.get('cancelled')]",
     "assert p.filter_rows([{'cancelled':True}, {'item':'a'}]) == [{'item':'a'}]"),
    ("dedup", "Keep the first event per ID", "def dedup(rows):\n    seen = set()\n    result = []\n    for r in rows:\n        if r['id'] not in seen:\n            result.append(r)\n            seen.add(r['id'])\n    return result",
     "assert p.dedup([{'id':1,'n':2},{'id':1,'n':3}]) == [{'id':1,'n':2}]"),
    ("group", "Group rows by item", "def group(rows):\n    result = {}\n    for r in rows:\n        result.setdefault(r['item'], []).append(r)\n    return result",
     "assert p.group([{'item':'a'}]) == {'a':[{'item':'a'}]}"),
    ("totals", "Sum quantities per item", "def totals(groups):\n    return {k: sum(r['qty'] for r in rows) for k, rows in groups.items()}",
     "assert p.totals({'a':[{'qty':2},{'qty':3}]}) == {'a':5}"),
    ("rank", "Rank totals deterministically", "def rank(totals):\n    return sorted(totals.items(), key=lambda pair: (-pair[1], pair[0]))",
     "assert p.rank({'b':2,'a':2,'c':3}) == [('c',3),('a',2),('b',2)]"),
    ("report", "Produce the integrated report", "def report(lines):\n    return rank(totals(group(dedup(filter_rows(normalize(parse(lines)))))))",
     """assert p.report(['{"id":1,"item":" A ","qty":2}', '{"id":1,"item":"a","qty":9}']) == [('a',2)]"""),
]


def run(mode, fault=None):
    with tempfile.TemporaryDirectory(prefix="supervisor-qa-bench-") as tmp:
        root = Path(tmp)
        config = create_fixture(root / "project")
        project = config.parent
        cfg = json.loads(config.read_text(encoding="utf-8"))
        (project / "source/calc.py").unlink()
        (project / "source/test_calc.py").unlink()
        (project / "source/pipeline.py").write_text('"""Reporting pipeline."""\n', encoding="utf-8")
        cfg.update(workflow="routed", source_files=["pipeline.py"],
                   objective="Deliver an inventory reporting pipeline",
                   independent_qa={"mode": mode, "sprints": 5},
                   validation_commands=[[sys.executable, "-B", "-c", "pass"]],
                   test_commands=[[sys.executable, "-B", str(root / "check.py")]])
        tasks, solutions, assertions = [], {}, {}
        for i, (name, description, code, assertion) in enumerate(FEATURES, 1):
            tid = f"REPORT-{i}"
            tasks.append({"id": tid, "summary": description, "scope": ["pipeline.py"],
                          "criteria": [description], "requirement_ids": [f"R-{i}"],
                          "evidence": [str(root / "check.py")], "priority": 10 - i})
            if fault == "defect" and name == "totals":
                code = "def totals(groups):\n    return {k: len(rows) for k, rows in groups.items()}"
            if fault == "regression" and name == "totals":
                code += "\ndef parse(lines):\n    return []"
            solutions[tid] = {"file": "pipeline.py", "code": code}
            assertions[tid] = assertion
        (project / "tasks.json").write_text(json.dumps(tasks), encoding="utf-8")
        (root / "check.py").write_text(
            "import json, os, sys\nsys.path.insert(0, os.getcwd())\nimport pipeline as p\n"
            f"assertions = {assertions!r}\n"
            f"state = {str(project / 'state/state.json')!r}\n"
            "from pathlib import Path\n"
            "accepted = [d['task_id'] for d in json.loads(Path(state).read_text())['decisions'] if d['outcome']=='accepted'] if Path(state).exists() else []\n"
            "for tid in [*accepted, os.environ['AGENCY_TASK_ID']]:\n    exec(assertions[tid])\n",
            encoding="utf-8")
        config.write_text(json.dumps(cfg), encoding="utf-8")
        control = root / "control.json"
        control.write_text(json.dumps({"benchmark_solutions": solutions}), encoding="utf-8")
        env = dict(os.environ, FAKE_CODEX_CONTROL=str(control))
        start = time.perf_counter()
        proc = subprocess.run([sys.executable, "-B", str(ROOT / "supervisor/agency.py"),
                               "--config", str(config), "run", "--cycles", "6" if fault else "20"],
                              env=env, capture_output=True, text=True, timeout=600)
        elapsed = time.perf_counter() - start
        if proc.returncode:
            raise RuntimeError(proc.stderr + proc.stdout)
        state = json.loads((project / "state/state.json").read_text(encoding="utf-8"))
        events = read_events(project / "state")
        starts = [e for e in events if e["event"] == "phase_started"]
        finishes = [e for e in events if e["event"] == "phase_finished"]
        qa_phases = {"routed_qa", "oversight_qa"}
        usage = [e["usage"] for e in finishes if e.get("usage")]
        tokens = {k: sum(u[k] for u in usage if k in u) if any(k in u for u in usage) else None
                  for k in ("input_tokens", "cached_input_tokens", "output_tokens")}
        qa_wait = sum(s.get("phase_seconds", {}).get("routed_qa", 0)
                      for d in state.get("decisions", [])
                      for s in [json.loads((Path(d["proof_path"]) / "result.json").read_text(encoding="utf-8")).get("sprint_metrics", {})])
        qa_wait += (state.get("independent_qa") or {}).get("foreground_wait_seconds", 0)
        accepted = len(state["decisions"])
        rejections = state.get("rejections", [])
        findings = []
        for d in state["decisions"]:
            proof = d.get("validation", {}).get("independent_qa", {})
            path = proof.get("path") or proof.get("evidence_path")
            if path:
                findings.extend(json.loads(Path(path).read_text(encoding="utf-8")).get("findings", []))
        findings.extend((state.get("independent_qa") or {}).get("findings", {}).values())
        return {"policy": mode, "fault_injected": fault, "accepted_requirements": accepted,
                "model_calls": len(starts), "qa_calls": sum(e["phase"].split(".")[0] in qa_phases for e in starts),
                "calls_per_requirement": len(starts) / accepted if accepted else None,
                "tokens_reported_by_double": tokens,
                "uncached_input_tokens": (tokens["input_tokens"] - tokens["cached_input_tokens"]
                    if tokens["input_tokens"] is not None and tokens["cached_input_tokens"] is not None else None),
                "elapsed_seconds": round(elapsed, 3), "requirements_per_second": round(accepted / elapsed, 4),
                "time_to_verified_completion": round(elapsed, 3) if state.get("queue", {}).get("requirements", {}).get("verified_current") else None,
                "mean_sprint_seconds": round(sum(json.loads((Path(d["proof_path"]) / "result.json").read_text(encoding="utf-8"))
                    .get("sprint_metrics", {}).get("seconds", 0) for d in state["decisions"]) / accepted, 3) if accepted else None,
                "foreground_qa_seconds": round(qa_wait, 3),
                "rejected_attempts": len(rejections), "break_fix_assignments": sum(t.get("queue") == "break-fix"
                    for t in state.get("routed_tasks", {}).values()),
                "injected_fault_rejected": any(r.get("task_id") == "REPORT-6" for r in rejections) if fault else None,
                "qa_findings": len(findings), "false_positive_findings": len(findings) if not fault else None,
                "rejected_attempt_rate": len(rejections) / (accepted + len(rejections)) if accepted + len(rejections) else None,
                "injected_defect_detection_rate": float(any(r.get("task_id") == "REPORT-6" for r in rejections)) if fault else None,
                "injected_regression_detection_rate": float(any(r.get("task_id") == "REPORT-6" for r in rejections)) if fault == "regression" else None,
                "verified_completion": bool(state.get("queue", {}).get("requirements", {}).get("verified_current"))}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--fault", action="store_true", help="Also inject a defect and a delivered-feature regression")
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    result = json.dumps({"model": "deterministic test double; token counts are synthetic",
                      "runs": [run(mode, fault) for fault in ([None, "defect", "regression"] if args.fault else [None])
                               for mode in ("synchronous", "asynchronous")]}, indent=2)
    if args.output:
        args.output.write_text(result + "\n", encoding="utf-8")
    else:
        print(result)
