"""Optional live AppContainer assertion integration using a provisioned runtime."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import unittest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "supervisor"))
import agency
import isolated_worker
import project_runner


@unittest.skipUnless(os.name == "nt" and os.environ.get("SUPERVISOR_TEST_RUNTIME"),
                     "Set SUPERVISOR_TEST_RUNTIME to a self-contained pinned Windows Python runtime")
class WindowsProtectedWorkerTests(unittest.TestCase):
    def test_real_protected_runner_rejects_forged_count_and_accepts_correct_behavior(self):
        with tempfile.TemporaryDirectory(prefix="supervisor-worker-test-") as tmp:
            root = Path(tmp).resolve()
            demo = root / "demo"
            subprocess.run([sys.executable, "-B", str(ROOT / "tools/prepare.py"), "demo",
                            "--workspace", str(demo), "--runtime", os.environ["SUPERVISOR_TEST_RUNTIME"],
                            "--codex", sys.executable], check=True)
            cfg = agency.config_from(demo / "project.json")
            state = Path(cfg["state_dir"])
            for i, code in enumerate(("def add(a,b): return a+b\n",
                                      "def add(a,b):\n    print('Ran 1 tests')\n    raise SystemExit(0)\n")):
                (demo / "source/calc.py").write_text(code)
                base = agency.snapshot(cfg)
                cycle = state / "runs" / f"cycle-{i+1:06d}-worker"
                cycle.mkdir(parents=True)
                (cycle / "evidence").mkdir()
                stage = cycle / "stage"
                agency.make_stage(cfg, base, stage, cycle, lambda: False)
                pairs = project_runner.protected_commands(cfg)
                results, _ = agency.run_checks(cfg, {"active": {"started_epoch": time.time()}}, state,
                    cycle, agency.stage_config(cfg, stage, base), base, base, {"id": "WORKER"},
                    lambda: False, "protected_commands", isolated=True,
                    commands=[pair[0] for pair in pairs], count_rules=[pair[1] for pair in pairs])
                row = results[0]
                self.assertFalse(row.get("worker_error"), row)
                self.assertEqual(row["exit_code"], i)
                self.assertEqual(row["test_count"], 1 if i == 0 else None)
                self.assertEqual(row["candidate_calls"][0]["exit_code"], 0)
                self.assertFalse(isolated_worker.pending(cycle))
                records = list((cycle / "evidence/worker-boundaries").glob("*.json"))
                self.assertTrue(records)
                for record in records:
                    self.assertEqual(json.loads(record.read_text())["state"], "released")

    def test_killed_worker_reconciles_external_pinned_read_roots(self):
        from inventory import sha
        with tempfile.TemporaryDirectory(prefix="supervisor-worker-recovery-") as tmp:
            root = Path(tmp).resolve()
            demo = root / "demo"
            subprocess.run([sys.executable, "-B", str(ROOT / "tools/prepare.py"), "demo",
                            "--workspace", str(demo), "--runtime", os.environ["SUPERVISOR_TEST_RUNTIME"],
                            "--codex", sys.executable], check=True)
            profile = demo / "project.json"
            raw = json.loads(profile.read_text())
            suite = Path(raw["protected_suite"]["root"])
            protected = suite / "test_calc.py"
            protected.write_text("import unittest\nfrom supervisor_blackbox import check\n"
                                 "class Addition(unittest.TestCase):\n"
                                 "    def test_add(self):\n"
                                 "        result=check(['python.exe','-B','-c','import time;time.sleep(120)'])\n"
                                 "        self.assertEqual(result.exit_code,0)\n")
            manifest = Path(raw["protected_suite"]["manifest"])
            manifest.write_text(json.dumps({"test_calc.py": sha(protected)}))
            raw["protected_suite"]["sha256"] = sha(manifest)
            read = root / "external-read"
            read.mkdir()
            data = read / "pinned.txt"
            data.write_text("pinned")
            read_manifest = root / "read-manifest.json"
            read_manifest.write_text(json.dumps({"pinned.txt": sha(data)}))
            raw["project_qa"] = {"read_roots": [{"path": str(read), "manifest": str(read_manifest),
                                                "sha256": sha(read_manifest)}]}
            profile.write_text(json.dumps(raw))
            cfg = agency.config_from(profile)
            state = Path(cfg["state_dir"])
            cycle = state / "runs/cycle-000001-killed"
            cycle.mkdir(parents=True)
            evidence = cycle / "evidence"
            evidence.mkdir()
            base = agency.snapshot(cfg)
            stage = cycle / "stage"
            agency.make_stage(cfg, base, stage, cycle, lambda: False)
            command, rule = project_runner.protected_commands(cfg)[0]
            stem = "protected_commands-0"
            agency.write_json(evidence / "project-qa-plan.json", {
                "version": 2, "task_id": "KILL", "candidate": agency.identity(base),
                "files": base["files"], "commands": {stem: command},
                "configuration_sha256": project_runner.check_configuration(cfg),
                "count_rules": {stem: rule}, "check_artifacts": []})
            env = agency.base_env(cfg, cycle, stage, base, base, {"id": "KILL"})
            proc = subprocess.Popen([sys.executable, "-I", "-B", str(ROOT / "supervisor/project_runner.py"),
                                     "--config", str(profile), "--stem", stem, "--timeout", "180"],
                                    cwd=stage, env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
            record_path = None
            try:
                deadline = time.monotonic() + 30
                while time.monotonic() < deadline and proc.poll() is None:
                    for path in (evidence / "worker-boundaries").glob("*.json"):
                        record = json.loads(path.read_text())
                        if record["state"] == "active" and record.get("pid"):
                            record_path = path
                            break
                    if record_path:
                        break
                    time.sleep(.1)
                if record_path is None:
                    if proc.poll() is None:
                        proc.kill()
                    stdout, stderr = proc.communicate(timeout=15)
                    self.fail("AppContainer did not become active. Exit: " + str(proc.returncode)
                              + " stdout: " + stdout.decode(errors="replace")[-2000:]
                              + " stderr: " + stderr.decode(errors="replace")[-2000:])
                proc.kill()
                proc.communicate(timeout=15)
                # Closing the owned job terminates the candidate on parent death.
                time.sleep(.5)
                self.assertIn(record_path, isolated_worker.pending(cycle))
                isolated_worker.reconcile_record(record_path, state, cfg.get("toolchain_root"), cfg)
                recovered = json.loads(record_path.read_text())
                self.assertEqual(recovered["state"], "released")
                self.assertFalse(isolated_worker.pending(cycle))
                for grant in recovered["grants"]:
                    probe = dict(os.environ, SUPERVISOR_GRANT_PATH=grant, SUPERVISOR_GRANT_SID=recovered["sid"])
                    result = subprocess.run(["powershell.exe", "-NoProfile", "-Command",
                        "$ErrorActionPreference = 'Stop'; "
                        "$acl = [System.IO.Directory]::GetAccessControl($env:SUPERVISOR_GRANT_PATH); "
                        "$rules = $acl.GetAccessRules($true, $true, [System.Security.Principal.SecurityIdentifier]); "
                        "[bool]($rules | Where-Object {$_.IdentityReference.Value -eq $env:SUPERVISOR_GRANT_SID}); exit 0"],
                        env=probe, capture_output=True, text=True)
                    self.assertEqual(result.returncode, 0, f"ACL inspection failed for {grant}: {result.stderr}")
                    self.assertEqual(result.stdout.strip(), "False")
            finally:
                if proc.poll() is None:
                    proc.kill()
                    proc.communicate()
                for pending in isolated_worker.pending(cycle):
                    isolated_worker.reconcile_record(pending, state, cfg.get("toolchain_root"), cfg)


if __name__ == "__main__":
    unittest.main()
