"""Deterministic journal timings and explicitly modeled workload counts."""
import argparse
import json
from pathlib import Path
import sys
import tempfile
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "supervisor"))
import governance as gov


def journal(size):
    with tempfile.TemporaryDirectory(prefix="supervisor-benchmark-") as tmp:
        root = Path(tmp)
        for i in range(size):
            gov.append(root, {"id": str(i), "event": "benchmark"})
        start = time.perf_counter()
        for i in range(size, size + 100):
            gov.append(root, {"id": str(i), "event": "benchmark"})
        return {"history": size, "appends": 100, "seconds": round(time.perf_counter() - start, 4)}


def projection(n, group_size=5):
    groups = [min(group_size, n - i) for i in range(0, n, group_size)]
    floor = 0
    calls = launches = 0
    for group in groups:
        floor += group
        calls += floor
        launches += (floor + 15) // 16
    return {"requirements": n, "group_size": group_size, "transactions": len(groups),
            "protected_calls": calls, "host_batches": launches,
            "old_single_task_protected_calls": n * (n + 1) // 2}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--journal", action="store_true", help="Measure durable filesystem appends")
    args = parser.parse_args()
    result = {"modeled": [projection(n) for n in (10, 50, 100)]}
    if args.journal:
        result["measured_journal"] = [journal(n) for n in (1000, 10000)]
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
