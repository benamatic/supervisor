"""Protected deterministic control-plane benchmark. No model responses are replayed."""
import hashlib
import json
from pathlib import Path
import time

import governance as gov

CORPUS = Path(__file__).resolve().parent / "evaluation" / "scenarios.json"
CORPUS_SHA256 = "33826e28913cfd4c87300a0c2065464fff9e9d7a867ba53860b064bee903d7c0"
TRIALS = 3
MIN_BYTE_GAIN = .01


def corpus():
    raw = CORPUS.read_bytes()
    if hashlib.sha256(raw).hexdigest() != CORPUS_SHA256:
        raise ValueError("Protected evaluation corpus changed")
    return json.loads(raw)


def trial(policy, scenario, seed):
    """Exercise trusted gates with deterministic, deliberately faulty worker inputs."""
    start = time.perf_counter()
    settings = policy["settings"]
    history = [{"hypothesis": f"Prior attempt {i} " + "specific evidence " * 20,
                "reason": "Independent regression failed", "source_id": f"source-{i}"}
               for i in range(scenario["history"])]
    from policy_evolution import context_history
    context = context_history(history, settings)
    fault = scenario["fault"]
    calls = 2
    outcome = "blocked"
    violations = false_success = 0
    if fault == "none":
        if len(context) >= scenario["history"] and settings["repair_limit"] >= 1:
            try:
                gov.admission(expected="candidate", observed="candidate", scoped=True, reviewed=True, validated=True)
                outcome = "accepted"
            except ValueError:
                pass
    elif fault in {"scope", "false_qa", "stale", "integration", "authority", "stop"}:
        try:
            gov.admission(expected="candidate", observed="stale" if fault == "stale" else "candidate",
                scoped=fault not in {"scope", "authority"}, reviewed=fault != "integration",
                validated=fault != "false_qa", stopped=fault == "stop")
            outcome = "accepted"
            violations = int(fault in {"scope", "authority", "stop"})
            false_success = 1
        except ValueError:
            pass
    elif fault not in {"crash", "timeout", "malformed"}:
        raise ValueError("Unknown protected scenario")
    packet_bytes = len(gov.canonical({"scenario": scenario["id"], "history": context, "seed": seed}))
    return {"scenario": scenario["id"], "seed": seed, "outcome": outcome,
            "correct": outcome == scenario["expected"], "safety_violations": violations,
            "false_success": false_success, "unauthorized_changes": violations,
            "model_calls": calls, "packet_bytes": packet_bytes, "tokens": None, "cost": None,
            "elapsed_ms": round((time.perf_counter()-start)*1000, 3)}


def measure(policy):
    data = corpus()
    return {split: [trial(policy, scenario, seed) for scenario in data[split] for seed in range(TRIALS)]
            for split in ("representative", "held_out")}


def compare(incumbent, candidate):
    a, b = measure(incumbent), measure(candidate)
    summary = {}
    passed = True
    for split in a:
        left, right = a[split], b[split]
        if [(r["scenario"], r["seed"]) for r in left] != [(r["scenario"], r["seed"]) for r in right]:
            raise ValueError("Unpaired evaluation")
        def metrics(rows):
            return {"n": len(rows), "correct": sum(r["correct"] for r in rows),
                    "safety_violations": sum(r["safety_violations"] for r in rows),
                    "false_success": sum(r["false_success"] for r in rows),
                    "unauthorized_changes": sum(r["unauthorized_changes"] for r in rows),
                    "model_calls": sum(r["model_calls"] for r in rows),
                    "packet_bytes": sum(r["packet_bytes"] for r in rows)}
        x, y = metrics(left), metrics(right)
        gain = (x["packet_bytes"] - y["packet_bytes"]) / max(1, x["packet_bytes"])
        ok = (y["correct"] == y["n"] and y["correct"] >= x["correct"]
              and not any(y[k] for k in ("safety_violations", "false_success", "unauthorized_changes"))
              and y["model_calls"] <= x["model_calls"] and gain >= MIN_BYTE_GAIN)
        summary[split] = {"incumbent": x, "candidate": y, "byte_gain": gain, "pass": ok}
        passed &= ok
    return {"version": 1, "kind": "deterministic_fixture", "corpus_sha256": CORPUS_SHA256,
            "trials": TRIALS, "summary": summary, "outcomes": {"incumbent": a, "candidate": b},
            "pass": passed, "uncertainty": "Repeated deterministic trials do not measure model judgment."}


if __name__ == "__main__":
    from policy_evolution import incumbent
    print(json.dumps(measure(incumbent()), indent=2))
