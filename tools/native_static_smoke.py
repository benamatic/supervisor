"""Run a real, bounded standalone web build and browser smoke. Retains evidence."""
import argparse
import hashlib
import json
from pathlib import Path
import sys
import tempfile
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "supervisor"))
from native_qa import integration as n


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--install-root", type=Path, required=True)
    parser.add_argument("--evidence-root", type=Path, required=True)
    args = parser.parse_args()
    root = args.evidence_root.resolve()
    if root.exists() and any(root.iterdir()):
        parser.error("Use a new empty evidence directory")
    root.mkdir(parents=True, exist_ok=True)
    runtime = json.loads((args.install_root / "capabilities.json").read_text(encoding="utf-8"))["registered"]["static_web"]["runtime"]
    recipe = {"provider": "static_web", "deployment": {"kind": "static_web", "runtime": runtime}}
    def actions(path):
        return [{"operation": "navigate", "path": path},
                {"operation": "click", "selector": "role:button:Cancel"},
                {"operation": "assert", "selector": "#status", "operator": "equal", "expected": "Cancelled"}]
    checks = [{"id": name, "platform": "web", "requirements": [name], "paths": ["*.html"], "actions": actions(path)}
              for name, path in (("cancel", "/"), ("control", "/bad.html"))]
    cfg = {"native_qa": {"project": "static-smoke", "install_root": str(args.install_root.resolve()),
                         "builds": {"web": recipe}, "checks": checks}}
    started = time.monotonic()
    with tempfile.TemporaryDirectory() as temp:
        source = Path(temp)
        for name, result in (("index.html", "Cancelled"), ("bad.html", "Completed")):
            html = f"""<button onclick="document.querySelector('#status').textContent='{result}'">Cancel</button><div id='status'>Playing</div>"""
            (source / name).write_text(html, encoding="utf-8")
        files = {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in source.iterdir()}
        candidate = {"source_id": n.c.digest(files), "tree_id": n.c.digest(files), "candidate_id": "live-smoke"}
        build_started = time.monotonic()
        n.environment(cfg["native_qa"], checks[0], candidate, root, source, files)
        build_seconds = round(time.monotonic() - build_started, 3)
        first = n.run_review(cfg, root, candidate, final=True, source=source, files=files,
                             definitions={"cancel": {"text": "Cancel stops playback"}})
        rows = n.run_review(cfg, root, candidate, final=True, source=source, files=files,
                            definitions={"cancel": {"text": "Cancel stops playback"}, "control": {"text": "Negative control"}})
        assert len(first) == 1 and first[0]["status"] == "passed", first
        assert [r["status"] for r in rows] == ["passed", "failed"], rows
        assert n.release_ready(cfg, root, candidate, first, {"cancel": {}})
        assert not n.release_ready(cfg, root, candidate, rows, {"cancel": {}, "control": {}})
        report = {"execution": "integrated local Chromium", "candidate": candidate, "build_seconds": build_seconds,
                  "first": first, "review": rows, "release_positive": True, "release_negative": False,
                  "total_seconds": round(time.monotonic() - started, 3),
                  "active_leases": n.manager(root, cfg["native_qa"], readonly=True).status()["leases"]}
    (root / "smoke-report.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(json.dumps({"build_seconds": build_seconds, "first": [r["status"] for r in first],
                      "review": [r["status"] for r in rows], "total_seconds": report["total_seconds"],
                      "active_leases": len(report["active_leases"]), "report": str(root / "smoke-report.json")}, indent=2))


if __name__ == "__main__":
    main()
