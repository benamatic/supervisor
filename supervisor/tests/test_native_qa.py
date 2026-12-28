"""Focused native coordinator contracts. Providers here are controlled doubles."""
import hashlib
import json
import os
from pathlib import Path
import sys
import subprocess
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import change_qa
import qa_oversight
import qa_coverage
import agency
from native_qa import setup
from native_qa import contracts as c, integration as n
from native_qa.manager import Manager
from native_qa.node_server import Service
from native_qa.build import Builds
from native_qa import qemu
from native_qa.vm import VM

SHA = "a" * 64
CANDIDATE = {"source_id": SHA, "tree_id": SHA, "candidate_id": "project-aaaaaaaaaaaa"}
IMAGE = "example/image@sha256:" + SHA


def actions(name):
    return [{"operation": "navigate", "path": "/"}, {"operation": "click", "selector": "role:button:Cancel"},
            {"operation": "assert", "selector": "#status", "operator": "equal", "expected": name}]


class Provider:
    execution_kind = "native"  # Simulates the trusted adapter contract only.

    def __init__(self):
        self.creates = self.resets = self.destroys = 0
        self.actual = "Cancelled"

    def create(self, lease):
        self.creates += 1
        return {"platform": lease["platform"], "artifact_sha256": json.loads(lease["config"]).get("artifact_sha256")}

    def reset(self, lease):
        self.resets += 1

    def destroy(self, lease):
        self.destroys += 1

    def execute(self, lease, action):
        return {"passed": True, "actual": self.actual} if action["operation"] == "assert" else {"passed": True}


class NativeTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.provider = Provider()
        self.manager = Manager(self.root / "native-qa", {"web": self.provider})
        self.checks = [{"id": rid, "platform": "web", "requirements": [rid], "paths": [path],
                        "actions": actions("Cancelled"), "finding": {"severity": "high", "files": [path],
                        "summary": "Cancellation fails", "remediation": "Fix cancellation",
                        "acceptance": "Cancellation stops playback"}}
                       for rid, path in (("audio", "audio.py"), ("display", "display.py"))]
        (self.root / "capabilities.json").write_text(json.dumps(
            {"manifest_version": setup.MANIFEST["version"], "registered": {"web": {"image": "sha256:" + SHA}}}))
        self.p = {"project": "test", "install_root": str(self.root),
                  "builds": {"web": {"deployment": {"browser_image": "sha256:" + SHA}}}, "checks": self.checks}
        self.cfg = {"mode": "fixture", "native_qa": self.p, "independent_qa": {"mode": "asynchronous"},
                    "workflow": "routed", "change_qa": {"mode": "targeted", "requirements": {
                        "audio": {"paths": ["audio.py"], "depends_on": ["shared"], "complete": True},
                        "display": {"paths": ["display.py"], "depends_on": ["shared"], "complete": True},
                        "shared": {"paths": ["shared.py"], "complete": True}}}}

    def test_exited_guest_cleanup_and_uncertain_ownership(self):
        provider = VM(self.root / "disposable", "windows", "qemu")
        lease = {"id": "exit-probe"}
        folder = provider.directory(lease)
        folder.mkdir()
        disk = folder / "guest.qcow2"
        disk.touch()
        child = subprocess.Popen([sys.executable, "-c", "pass"])
        child.wait(timeout=10)
        state = {"name": "sqa-exit-probe", "disk": str(disk), "qmp_port": 1}
        vm_state = folder / "vm.json"
        vm_state.write_text(json.dumps(state), encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "Missing owned QEMU process identity"):
            provider.destroy(lease)
        self.assertTrue(disk.exists())
        state.update(pid=child.pid, name="sqa-other-lease")
        vm_state.write_text(json.dumps(state), encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "ownership mismatch"):
            provider.destroy(lease)
        self.assertTrue(disk.exists())
        state["name"] = "sqa-exit-probe"
        vm_state.write_text(json.dumps(state), encoding="utf-8")
        with patch.object(qemu, "qmp", return_value={"status": "running"}):
            with self.assertRaisesRegex(ValueError, "control endpoint remains active"):
                provider.destroy(lease)
        self.assertTrue(disk.exists())
        for error in (TimeoutError, RuntimeError):
            with patch.object(qemu, "qmp", side_effect=error):
                with self.assertRaises(error):
                    provider.destroy(lease)
            self.assertTrue(disk.exists())
        with patch.object(qemu, "qmp", side_effect=ConnectionRefusedError) as control:
            provider.destroy(lease)
            self.assertEqual(control.call_args.kwargs, {"query": "query-status"})
        self.assertFalse(folder.exists())
        with self.assertRaisesRegex(RuntimeError, "exit is unverified"):
            qemu.wait_exited({"pid": os.getpid()}, timeout=0)

    def test_interrupted_recovery_lease_is_not_swept_as_ordinary_qa(self):
        from native_qa.recovery import RecoveryOperation

        class ControlledVM(VM):
            def create(self, lease):
                return {"platform": "windows"}

            def ready(self, lease):
                return {"passed": True}

            def destroy(self, lease):
                raise AssertionError("Recovery target must remain retained")

        base = self.root / "base.qcow2"
        base.touch()
        provider = ControlledVM(self.root / "vms", "windows", "qemu")
        contract = {"version": 1, "operation_id": "capture", "plan_sha256": SHA,
                    "media_sha256": SHA, "repository_bytes": 8 * 1024**2, "target_access": "read_only"}
        config = {"vm": {"disk": str(base), "sha256": SHA, "qemu": {"root": "fixture"}},
                  "candidate": CANDIDATE, "artifact": {"sha256": SHA}, "recovery": contract}
        with patch.dict(os.environ, {"SUPERVISOR_NATIVE_CAPACITY_DIR": str(self.root / "capacity")}):
            root = self.root / "reviewed-recovery"
            manager = Manager(root, {"windows": provider}, max_active=1)
            lease = manager.acquire("test", "windows", CANDIDATE, config)
            with patch.object(RecoveryOperation, "verify_approval", side_effect=ValueError("approval checksum differs")):
                with self.assertRaisesRegex(ValueError, "approval checksum"):
                    manager.begin_recovery(lease, "b" * 64)
            with (patch.object(RecoveryOperation, "verify_approval"), patch.object(RecoveryOperation, "verify_media"),
                  patch.object(RecoveryOperation, "state"),
                  patch.object(RecoveryOperation, "prepare", return_value={"phase": "prepared"})):
                manager.begin_recovery(lease, SHA)
            manager.unlock(lease)
            recovered = Manager(root, {"windows": provider}, max_active=1)
            self.assertEqual(recovered.lease(lease)["state"], "recovery")
            self.assertEqual(recovered.recover()[0]["lease"], lease)
            self.assertEqual(recovered.status()["leases"][0]["recovery"]["phase"], "reconciliation_required")
            with self.assertRaisesRegex(ValueError, "before resetting"):
                recovered.reset(lease)
        with self.assertRaisesRegex(ValueError, "Writable recovery"):
            c.recovery_contract(dict(contract, target_access="writable"))

    def test_selection_batch_reuse_and_release(self):
        for check in self.checks:
            check["fixture_state"] = {"version": "1", "paths": ["shared.py"], "reset": "web_context"}
        required = dict.fromkeys(("audio", "display", "shared"), {})
        rules = [dict(requirement_ids=x["requirements"]) for x in self.checks]
        before = {"audio.py": "1", "display.py": "1", "shared.py": "1"}
        target = dict(before, **{"audio.py": "2"})
        impact = change_qa.select(self.cfg, required, rules, before, target)
        self.assertEqual(impact["impacted"], ["audio"])
        shared = change_qa.select(self.cfg, required, rules, before, dict(before, **{"shared.py": "2"}))
        self.assertEqual(shared["impacted"], ["audio", "display", "shared"])
        unknown = change_qa.select(self.cfg, required, rules, before, dict(before, **{"unknown": "1"}))
        self.assertEqual(unknown["impacted"], ["audio", "display", "shared"])
        config = {"candidate": CANDIDATE, "build": SHA, "artifact_sha256": SHA}
        with patch.object(n, "manager", return_value=self.manager), patch.object(n, "environment", return_value=config):
            definitions = {r: {"text": r} for r in required}
            n.run_review(self.cfg, self.root, CANDIDATE, final=True, files=before, definitions=definitions)
            audio_candidate = dict(CANDIDATE, candidate_id="project-bbbbbbbbbbbb")
            rows = n.run_review(self.cfg, self.root, audio_candidate, [{"path": "audio.py"}], impact=impact,
                                files=target, definitions=definitions)
            self.assertEqual([(r["id"], r["status"]) for r in rows],
                             [("audio", "passed"), ("display", "deferred")])
            self.assertNotIn("evidence", rows[1])
            routine = n.run_review(self.cfg, self.root, audio_candidate, impact=impact,
                                   files=target, definitions=definitions)
            self.assertTrue(routine[0]["reused"])
            self.assertFalse(n.release_ready(self.cfg, self.root, audio_candidate, routine))
            final = n.run_review(self.cfg, self.root, audio_candidate, final=True, files=target, definitions=definitions)
            self.assertFalse(final[0].get("reused", False))
            self.assertEqual(final[0]["observation"]["candidate"], audio_candidate)
            self.assertEqual(self.provider.creates, 3)
            self.assertTrue(n.release_ready(self.cfg, self.root, audio_candidate, final))
            self.assertFalse(n.release_ready(self.cfg, self.root, audio_candidate, final[:1]))
            evidence = self.manager.root / (final[0]["evidence"] + ".json")
            evidence.write_text("{}", encoding="utf-8")
            self.assertFalse(n.release_ready(self.cfg, self.root, audio_candidate, final))
            shared_candidate = dict(CANDIDATE, candidate_id="project-cccccccccccc")
            widened = n.run_review(self.cfg, self.root, shared_candidate, impact=shared,
                                   files=dict(before, **{"shared.py": "2"}), definitions=definitions)
            self.assertEqual([r["id"] for r in widened], ["audio", "display"])
            self.assertTrue(all(r["status"] == "passed" for r in widened))
            for state in (None, {"version": "1", "paths": ["missing.py"], "reset": "web_context"}):
                self.checks[1].pop("fixture_state", None)
                if state:
                    self.checks[1]["fixture_state"] = state
                fresh = n.run_review(self.cfg, self.root, dict(CANDIDATE, candidate_id="project-dddddddddddd"),
                                     impact=impact, files=target, definitions=definitions)
                self.assertEqual(fresh[1]["status"], "deferred")

    def test_batch_failure_reproduction_and_diagnostic(self):
        config = {"candidate": CANDIDATE, "build": SHA, "artifact_sha256": SHA}
        with patch.object(n, "manager", return_value=self.manager), patch.object(n, "environment", return_value=config):
            self.provider.actual = "Completed"
            rows = n.run_review(self.cfg, self.root, CANDIDATE, final=True)
            self.assertEqual([r["status"] for r in rows], ["failed", "failed"])
            self.assertNotIn("reproduction", rows[0])
            n.corroborate(self.cfg, self.root, CANDIDATE, rows, [], None,
                          {"audio.py": SHA, "display.py": SHA}, lambda: False)
            self.assertTrue(n.matches_failure(self.cfg, self.root, CANDIDATE, "audio", rows[0]["reproduction"]))
            request = {"check_id": "audio", "requirement_id": "audio", "reason": "Inspect state",
                       "steps": [{"operation": "state", "selector": "#status", "value": "-"}]}
            _, plan = n.diagnostic_plan(self.p, request, ["audio"])
            self.assertEqual(plan[-1], self.checks[0]["actions"][-1])
            with self.assertRaises(ValueError):
                n.diagnostic_plan(self.p, request, ["display"])
            diagnostic = n.diagnose(self.cfg, self.root, CANDIDATE, [request], ["audio"], None, None, lambda: False)
            self.assertEqual(diagnostic[0]["status"], "failed")
            self.provider.actual = "Cancelled"
            repaired = dict(CANDIDATE, candidate_id="project-bbbbbbbbbbbb")
            replay = n.run_review(self.cfg, self.root, repaired, final=True, only="audio")
            self.assertEqual(replay[0]["status"], "passed")
        self.assertEqual(self.provider.creates, self.provider.destroys)

    def test_batch_resets_and_guards(self):
        config = {"candidate": CANDIDATE, "build": SHA, "artifact_sha256": SHA}
        with patch.object(n, "manager", return_value=self.manager), patch.object(n, "environment", return_value=config):
            rows = n.run_review(self.cfg, self.root, CANDIDATE, final=True)
        self.assertEqual([r["status"] for r in rows], ["passed", "passed"])
        self.assertEqual((self.provider.creates, self.provider.resets, self.provider.destroys), (1, 1, 1))
        with self.assertRaises(ValueError):
            qa_oversight.reserve_review(dict(self.cfg, independent_qa={"mode": "synchronous"}), {"scope": []})
        self.assertIsInstance(qa_oversight.reserve_review(self.cfg, {"scope": ["audio.py"]}), bool)
        legacy = {"mode": "fixture", "independent_qa": {"mode": "synchronous"}}
        self.assertTrue(qa_oversight.reserve_review(legacy, {"scope": []}))

    def test_android_port_at_create_boundary(self):
        service = Service({"platform": "android", "state_dir": str(self.root / "node"),
                           "max_active": 2, "max_memory_mb": 8192,
                           "projects": {"test": {"templates": {"base": {}}, "apps": {"app": {}}}}})
        captured = []
        def create(directory, state, template, app):
            captured.append(state)
        service.backend.create = create
        raw = b"apk"
        import base64
        service.create({"lease": "a" * 32, "project": "test", "template": "base", "app": "app",
                        "candidate": CANDIDATE, "expires": __import__("time").time() + 60, "memory": 1024,
                        "artifact": base64.b64encode(raw).decode(), "artifact_sha256": hashlib.sha256(raw).hexdigest()})
        self.assertEqual(captured[0]["port"], 5554)
        self.assertEqual(captured[0]["memory"], 1024)

    def test_restore_transport_requires_explicit_bound_contract(self):
        from native_qa import contracts as c
        from native_qa.recovery import RecoveryOperation
        contract = {"version": 2, "operation_id": "restore", "plan_sha256": SHA,
                    "media_sha256": SHA, "repository_bytes": 1024**2,
                    "target_access": "restore_write", "snapshot_sha256": SHA,
                    "target_logical_sha256": SHA, "target_logical_bytes": 1024**2, "nbd_sha256": SHA, "system_write_quota_bytes": 64 * 1024**2, "archive_key_sha256": SHA, "archive_key_path": str(Path(__file__).resolve())}
        self.assertEqual(c.recovery_contract(contract), contract)
        for change in ({"version": 1}, {"target_access": "writable"},
                       {"target_logical_bytes": 1025}, {"snapshot_sha256": "bad"}):
            with self.assertRaises(ValueError):
                c.recovery_contract(dict(contract, **change))
        operation = RecoveryOperation.__new__(RecoveryOperation)
        operation.contract = contract
        operation.restore = False
        operation.secondary = False
        operation.workspace = Path("workspace")
        operation.repository = Path("repository")
        operation.media = Path("media")
        operation.lease = {"id": "lease"}
        self.assertEqual(operation.boot_description("recovery")["target_access"], "restore_write")
        self.assertEqual(operation.boot_description("system", {"system_transport": {"url": "nbd://127.0.0.1:1/test"}})["target_access"], "read_only")

    def test_build_receipt_and_recovery(self):
        source = self.root / "source"
        source.mkdir()
        (source / "app.py").write_bytes(b"print('ok')")
        digest = hashlib.sha256((source / "app.py").read_bytes()).hexdigest()
        recipe = {"image": IMAGE, "command": ["build"], "output": "out.bin",
                  "deployment": {"kind": "web", "runtime_image": IMAGE, "entrypoint": ["/app/candidate"],
                                 "target": {"service": "app", "port": 8080}, "browser_image": "sha256:" + SHA}}
        calls = []
        def docker(args, timeout=120):
            calls.append(args[0])
            if args[0] == "cp" and str(args[1]).endswith(":/work/out.bin"):
                Path(args[2]).write_bytes(b"compiled")
            if args[0] == "inspect":
                return "exited" if "State.Status" in args[2] else "0"
            if args[0] == "commit":
                return "sha256:" + SHA
            if args[:2] == ["image", "inspect"]:
                return "null" if "Volumes" in args[3] else "sha256:" + SHA
            return ""
        builds = Builds(self.root)
        with patch("native_qa.build.docker", side_effect=docker), patch("native_qa.build.copy_executable"):
            first = builds.resolve(CANDIDATE, recipe, source, {"app.py": digest})
            second = builds.resolve(CANDIDATE, recipe, source, {"app.py": digest})
        self.assertEqual(first, second)
        self.assertEqual(calls.count("start"), 1)
        artifact = next((self.root / "native-qa/builds").glob("*/artifact"))
        artifact.write_bytes(b"changed")
        with self.assertRaises(ValueError):
            builds.resolve(CANDIDATE, recipe)
        lease = self.manager.acquire("test", "web", CANDIDATE, {})
        other = Manager(self.manager.root, {"web": self.provider})
        self.assertEqual(other.recover(), [])
        self.assertEqual(self.manager.lease(lease)["state"], "ready")
        self.manager.unlock(lease)  # Simulate process death releasing the OS lock.
        self.assertEqual(other.recover(), [])
        self.assertEqual(self.manager.lease(lease)["state"], "closed")

    def test_native_finding_admission_and_coverage(self):
        config = {"candidate": CANDIDATE, "build": SHA, "artifact_sha256": SHA}
        tasks = self.root / "tasks.json"
        tasks.write_text(json.dumps([{"id": "T", "scope": ["audio.py"], "requirement_ids": ["audio"]}]))
        self.cfg["tasks_file"] = str(tasks)
        cycle = self.root / "runs/cycle-000000-aaaaaaaa"
        (cycle / "evidence").mkdir(parents=True)
        definitions = {"audio": {"text": "Cancel stops playback"}, "display": {"text": "Display works"}}
        current = dict(CANDIDATE, files={"audio.py": SHA, "display.py": SHA})
        with patch.object(n, "manager", return_value=self.manager), patch.object(n, "environment", return_value=config):
            self.provider.actual = "Completed"
            rows = n.run_review(self.cfg, self.root, CANDIDATE, impact={"impacted": ["audio"]})
            n.corroborate(self.cfg, self.root, CANDIDATE, rows, [], None, current["files"], lambda: False)
            proposals, records = n.findings(self.cfg, self.root, CANDIDATE, rows, current["files"],
                definitions, cycle / "evidence/native-failures.json", agency)
            finding = qa_oversight.finding_record(proposals[0], CANDIDATE, current["files"], definitions)
            state = {"decisions": []}
            qa_oversight.admit_finding(agency, self.cfg, self.root, state, {}, finding, current,
                                      {"native": records}, cycle, definitions)
            task = next(iter(state["routed_tasks"].values()))
            self.assertEqual(task["origin"]["native_replay"]["id"], "audio")
            self.provider.actual = "Cancelled"
            repaired = dict(CANDIDATE, candidate_id="project-bbbbbbbbbbbb")
            replay = n.run_review(self.cfg, self.root, repaired, final=True, only="audio",
                                 purpose="repair")
            self.assertEqual(replay[0]["status"], "passed")
            final = n.run_review(self.cfg, self.root, repaired, final=True)
            index = {"gate": "gate", "summary_sha256": SHA, "receipt_sha256": SHA,
                     "requirements": {rid: {"definition": "definition", "proofs": {}} for rid in definitions}}
            qa_coverage.add_native(self.cfg, self.root, repaired, index, final)
            self.assertTrue(any(p.get("platform") == "web" for p in index["requirements"]["audio"]["proofs"].values()))
            with self.assertRaises(ValueError):
                qa_coverage.add_native(self.cfg, self.root, repaired, index, final[:1])

    def test_setup_resume_and_optional_failure(self):
        import contextlib
        import io
        root = self.root / "install"
        args = ["install", "--root", str(root), "--authorize", "--accept-licenses"]
        report = {"supported": True, "host": "windows", "capabilities": {
            "docker": {"available": True}, "docker_cli": {"available": True}}}
        with patch.object(setup, "diagnostics", return_value=report), \
             patch.object(setup, "browser", return_value={"image": "sha256:" + SHA, "verified": True}), \
             patch.object(setup, "verification_identity", return_value=SHA), \
             patch.object(setup, "mobile", side_effect=ValueError("SDK unavailable")), \
             contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(setup.main(args + ["--components", "web"]), 0)
            self.assertEqual(setup.main(args + ["--components", "android"]), 1)
            self.assertEqual(setup.main(args + ["--components", "web"]), 0)
        registered = json.loads((root / "capabilities.json").read_text())
        self.assertIn("web", registered["registered"])
        self.assertIn("android", registered["unavailable"])

    def test_reviewer_finding_requires_fresh_native_reproduction(self):
        self.checks[0].pop("finding")
        config = {"candidate": CANDIDATE, "build": SHA, "artifact_sha256": SHA}
        definitions = {"audio": {"text": "Cancel stops playback"}}
        proposal = {"severity": "high", "files": ["audio.py"], "requirement_ids": ["audio"],
                    "summary": "Cancellation fails", "evidence": "Playback continues",
                    "reproduction": "native:audio", "remediation": "Fix cancellation",
                    "acceptance": "Playback stops"}
        with patch.object(n, "manager", return_value=self.manager), patch.object(n, "environment", return_value=config):
            self.provider.actual = "Completed"
            rows = n.run_review(self.cfg, self.root, CANDIDATE, only="audio")
            n.corroborate(self.cfg, self.root, CANDIDATE, rows, [proposal], None, {"audio.py": SHA}, lambda: False)
            self.assertEqual(self.provider.creates, 2)
            _, records = n.findings(self.cfg, self.root, CANDIDATE, rows, {"audio.py": SHA}, definitions,
                                    self.root / "findings.json", agency, proposed=[proposal])
            self.assertEqual(records[0]["files"], ["audio.py"])

    def test_planned_scope_and_later_delivery(self):
        config = {"candidate": CANDIDATE, "build": SHA, "artifact_sha256": SHA}
        self.checks.append(dict(self.checks[0], id="mixed", requirements=["audio", "display"]))
        ledger = {"active": {"audio": {"text": "Cancel works"}, "display": {"text": "Display works"}},
                  "lifecycle": {"audio": "delivered", "display": "planned"}}
        q = {"last": None, "baseline": "base", "baseline_files": {}, "checkpoints": [], "findings": {}}
        context = qa_oversight._context(q, ledger, dict(CANDIDATE, files={}), [], {"decisions": []}, self.cfg)
        with patch.object(n, "manager", return_value=self.manager), patch.object(n, "environment", return_value=config) as env:
            rows = n.run_review(self.cfg, self.root, CANDIDATE, final=True,
                                definitions=context["applicable_definitions"])
            self.assertEqual([r["id"] for r in rows], ["audio"])
            self.assertEqual(env.call_count, 1)
            self.assertEqual(self.provider.creates, 1)
            self.assertEqual([x["id"] for x in n.diagnostic_catalog(self.p, context["applicable_definitions"])["checks"]], ["audio"])
            ledger["lifecycle"]["display"] = "delivered"
            scope = qa_oversight._context(q, ledger, dict(CANDIDATE, files={}), [], {"decisions": []}, self.cfg)["applicable_definitions"]
            rows = n.run_review(self.cfg, self.root, CANDIDATE, final=True, definitions=scope)
            self.assertEqual([r["id"] for r in rows], ["audio", "display", "mixed"])
            self.assertTrue(n.release_ready(self.cfg, self.root, CANDIDATE, rows, scope))

    def test_new_failure_invalidates_old_final_until_fresh_success(self):
        config = {"candidate": CANDIDATE, "build": SHA, "artifact_sha256": SHA}
        with patch.object(n, "manager", return_value=self.manager), patch.object(n, "environment", return_value=config):
            initial = n.run_review(self.cfg, self.root, CANDIDATE, final=True)
            self.provider.actual = "Completed"
            failed = n.run_review(self.cfg, self.root, CANDIDATE, final=True, only="audio")
            self.assertEqual(failed[0]["status"], "failed")
            self.assertFalse(n.release_ready(self.cfg, self.root, CANDIDATE, initial))
            self.assertFalse(self.manager.verify(initial[0]["evidence"], project="test", platform="web",
                candidate=CANDIDATE, config=config, test_id=n.test_identity(self.p, self.checks[0]),
                actions=self.checks[0]["actions"]))
            final = n.run_review(self.cfg, self.root, CANDIDATE, final=True)
            self.assertEqual([r["status"] for r in final], ["failed", "failed"])
            self.assertFalse(final[1].get("reused", False))
            index = {"gate": "gate", "summary_sha256": SHA, "receipt_sha256": SHA,
                     "requirements": {r: {"definition": "definition", "proofs": {}} for r in ("audio", "display")}}
            with self.assertRaises(ValueError):
                qa_coverage.add_native(self.cfg, self.root, CANDIDATE, index, initial)
            self.provider.actual = "Cancelled"
            recovered = n.run_review(self.cfg, self.root, CANDIDATE, final=True, only="audio")[0]
            self.assertEqual(recovered["status"], "passed")
            final = n.run_review(self.cfg, self.root, CANDIDATE, final=True)
            self.assertTrue(n.release_ready(self.cfg, self.root, CANDIDATE, final))
            self.assertFalse(n.release_ready(self.cfg, self.root, CANDIDATE, initial))


    def test_batched_contradiction_and_diagnostic_replay(self):
        config = {"candidate": CANDIDATE, "build": SHA, "artifact_sha256": SHA}
        check = self.checks[0]
        check["diagnostic_actions"] = [{"operation": "navigate", "path": "/details"}]
        check["diagnostic_assertions"] = {"audio": [
            {"operation": "assert", "selector": "#detail", "operator": "contains", "expected": "Cancelled"}]}
        definitions = {"audio": {"text": "Cancellation details show Cancelled"}}
        request = {"check_id": "audio", "requirement_id": "audio", "reason": "Inspect cancellation details",
                   "steps": [{"operation": "navigate", "selector": "/details", "value": "-"},
                             {"operation": "assert_contains", "selector": "#detail", "value": "Cancelled"}]}
        with patch.object(n, "manager", return_value=self.manager), patch.object(n, "environment", return_value=config):
            identity = n.test_identity(self.p, check)
            lease = self.manager.acquire("test", "web", CANDIDATE, config)
            old = self.manager.execute(lease, identity, check["actions"], keep=True)
            self.provider.actual = "Completed"
            bad = self.manager.execute(lease, identity, check["actions"], keep=True)
            self.manager.close(lease)
            binding = dict(project="test", platform="web", candidate=CANDIDATE, config=config,
                           test_id=identity, actions=check["actions"])
            self.assertTrue(self.manager.matches(bad, **binding, failed=True))
            self.assertFalse(self.manager.verify(old, **binding))
            diagnostic = n.diagnose(self.cfg, self.root, CANDIDATE, [request], definitions, None, {}, lambda: False)
            proposal = {"severity": "high", "requirement_ids": ["audio"], "files": ["audio.py"],
                        "reproduction": "native-diagnostic:0"}
            records = n.diagnostic_findings(self.cfg, self.root, CANDIDATE, diagnostic, [proposal], definitions,
                self.root / "diagnostic.json", agency, None, {"audio.py": SHA}, lambda: False)
            self.assertEqual(len(records), 1)
            n.validate_diagnostic_record(self.cfg, self.root, CANDIDATE, records[0]["native_diagnostic"], definitions)
            self.provider.actual = "Cancelled"
            repaired = dict(CANDIDATE, candidate_id="project-bbbbbbbbbbbb")
            ineligible, binding = n.diagnostic_replay(self.cfg, self.root, repaired, request, definitions)
            self.assertFalse(self.manager.verify(ineligible, **binding))
            evidence, binding = n.diagnostic_replay(self.cfg, self.root, repaired, request, definitions, purpose="repair")
            self.assertTrue(self.manager.verify(evidence, **binding))
            with self.assertRaises(ValueError):
                n.diagnostic_plan(self.p, dict(request, steps=[{"operation": "assert", "selector": "#detail",
                                                               "value": "Anything"}]), definitions)

    def test_repeatability_and_duplicate_corroboration(self):
        from check_unified_replay_fixture import exercise
        exercise(self, CANDIDATE)

    def test_scoped_recovery_and_unavailable_corroboration(self):
        from check_unified_replay_fixture import exercise_boundaries_and_unavailable
        exercise_boundaries_and_unavailable(self, CANDIDATE)

    def test_different_candidate_requires_its_own_observation(self):
        check = self.checks[0]
        identity = n.test_identity(self.p, check)
        def binding(candidate):
            config = {"candidate": candidate, "build": SHA, "artifact_sha256": SHA}
            return dict(project="test", platform="web", candidate=candidate,
                        config=config, test_id=identity, actions=check["actions"])
        def observe(bound):
            lease = self.manager.acquire("test", "web", bound["candidate"], bound["config"])
            return self.manager.execute(lease, identity, check["actions"])
        first = binding(CANDIDATE)
        passed = observe(first)
        self.provider.actual = "Completed"
        second = binding(dict(CANDIDATE, candidate_id="project-bbbbbbbbbbbb"))
        self.assertIsNone(self.manager.find_verified(**second))
        failed = observe(second)
        self.assertTrue(self.manager.matches(failed, **second, failed=True))
        self.assertIsNone(self.manager.find_verified(**second))
        self.assertEqual(self.manager.find_verified(**first), passed)
        self.provider.actual = "Cancelled"
        recovered = observe(second)
        self.assertEqual(self.manager.find_verified(**second), recovered)

    def test_guest_build_receipt_contract(self):
        from unittest.mock import MagicMock
        source = self.root / "source"
        source.mkdir()
        (source / "app.cs").write_bytes(b"candidate")
        files = {"app.cs": hashlib.sha256(b"candidate").hexdigest()}
        contract = {"command": ["build"], "output": "app.exe", "toolchain": "fixture",
                    "toolchain_command": ["version"]}
        recipe = {"guest_build": {"platform": "windows", "vm": {}, "name": "app", "contract": contract},
                  "deployment": {"kind": "windows", "config": {"template": "base"}}}
        vm = MagicMock()
        def streamed_build(lease, request):
            Path(request["output_path"]).write_bytes(b"binary")
            return {"sha256": hashlib.sha256(b"binary").hexdigest(), "recipe_sha256": c.digest(contract),
                    "files_sha256": c.digest(files)}
        vm.build.side_effect = streamed_build
        manager = MagicMock()
        manager.acquire.return_value = "lease"
        with patch("native_qa.vm.BuildVM", return_value=vm), patch("native_qa.manager.Manager", return_value=manager),              patch("native_qa.setup.host", return_value="windows"):
            config = Builds(self.root).resolve(CANDIDATE, recipe, source, files)
        self.assertEqual(config["artifact_sha256"], hashlib.sha256(b"binary").hexdigest())
        manager.close.assert_called_once_with("lease")
        self.assertEqual(vm.build.call_args.args[1]["recipe_sha256"], c.digest(contract))

    def test_readonly_release_rejects_supplied_stale_context(self):
        import routed
        config = {"candidate": CANDIDATE, "build": SHA, "artifact_sha256": SHA}
        ledger = {"active": {"audio": {"text": "Cancel works"}}, "lifecycle": {"audio": "delivered"},
                  "verification": {"audio": {"candidate": CANDIDATE, "gate_sha256": "gate"}}}
        (self.root / "requirements.json").write_text(json.dumps(ledger), encoding="utf-8")
        cycle = self.root / "runs/cycle-test/evidence"
        cycle.mkdir(parents=True)
        with patch.object(n, "manager", return_value=self.manager), patch.object(n, "environment", return_value=config):
            rows = n.run_review(self.cfg, self.root, CANDIDATE, final=True, definitions=ledger["active"])
            context = cycle / "oversight-context.json"
            context.write_text(json.dumps({"native_qa": rows}), encoding="utf-8")
            result = cycle / "oversight-result.json"
            result.write_text(json.dumps({"status": "completed", "result": {"status": "pass"},
                                          "context_sha256": agency.sha_file(context)}), encoding="utf-8")
            state = {"checkpoint": CANDIDATE, "decisions": [], "independent_qa": {"last": {
                "directory": str(cycle.parent), "result_sha256": agency.sha_file(result),
                "gate": "gate", "binding": "binding"}}}
            self.provider.actual = "Completed"
            n.run_review(self.cfg, self.root, CANDIDATE, final=True, only="audio")
            with patch.object(agency, "snapshot", return_value=CANDIDATE),                  patch.object(routed, "requirements", return_value=(ledger, [])),                  patch.object(routed, "gate_identity", return_value="gate"),                  patch.object(qa_oversight, "completion_binding", return_value="binding"),                  patch.object(qa_oversight, "review_gate", return_value="gate"),                  patch.object(qa_oversight, "view", return_value={"release_ready": True}):
                before = sorted(str(p) for p in self.root.rglob("*"))
                ready, reason = qa_oversight.release_check(agency, self.cfg, self.root, state)
                self.assertFalse(ready)
                self.assertIn("native platform verification", reason)
                self.assertEqual(before, sorted(str(p) for p in self.root.rglob("*")))

    def test_corrupt_later_observation_cannot_hide_contradiction(self):
        config = {"candidate": CANDIDATE, "build": SHA, "artifact_sha256": SHA}
        check = self.checks[0]
        identity = n.test_identity(self.p, check)
        binding = dict(project="test", platform="web", candidate=CANDIDATE, config=config,
                       test_id=identity, actions=check["actions"])
        def observe():
            lease = self.manager.acquire("test", "web", CANDIDATE, config)
            return self.manager.execute(lease, identity, check["actions"])
        old = observe()
        self.provider.actual = "Completed"
        failed = observe()
        (self.manager.root / (failed + ".json")).write_text("{}", encoding="utf-8")
        self.assertFalse(self.manager.verify(old, **binding))
        self.provider.actual = "Cancelled"
        fresh = observe()
        self.assertTrue(self.manager.verify(fresh, **binding))

    def test_required_acquisition_failure_and_recovery(self):
        self.p["checks"] = self.checks[:1]
        config = {"candidate": CANDIDATE, "build": SHA, "artifact_sha256": SHA}
        with patch.object(n, "manager", return_value=self.manager), patch.object(n, "environment", return_value=config):
            first = n.run_review(self.cfg, self.root, CANDIDATE, final=True)[0]
            with patch.object(self.provider, "create", side_effect=RuntimeError("device boot failed")):
                retry = n.run_review(self.cfg, self.root, CANDIDATE, final=True, only="audio")[0]
            self.assertEqual((first["status"], retry["status"]), ("passed", "unavailable"))
            self.assertFalse(n.release_ready(self.cfg, self.root, CANDIDATE, [first]))
            self.assertEqual(self.manager.status()["leases"], [])
            final = n.run_review(self.cfg, self.root, CANDIDATE, final=True)
            self.assertFalse(final[0].get("reused", False))
            self.assertTrue(n.release_ready(self.cfg, self.root, CANDIDATE, final))
            with patch.object(n, "environment", side_effect=ValueError("build unavailable")):
                n.run_review(self.cfg, self.root, CANDIDATE, final=True, only="audio")
            self.assertFalse(n.release_ready(self.cfg, self.root, CANDIDATE, final))
            fresh = n.run_review(self.cfg, self.root, CANDIDATE, final=True)
            self.assertTrue(n.release_ready(self.cfg, self.root, CANDIDATE, fresh))

    def test_corrupt_historical_result_does_not_block_other_candidates(self):
        check = self.checks[0]
        identity = n.test_identity(self.p, check)
        def observe(candidate):
            config = {"candidate": candidate, "build": SHA, "artifact_sha256": SHA}
            lease = self.manager.acquire("test", "web", candidate, config)
            result = self.manager.execute(lease, identity, check["actions"])
            binding = dict(project="test", platform="web", candidate=candidate, config=config,
                           test_id=identity, actions=check["actions"])
            return result, binding
        first, old = observe(CANDIDATE)
        self.provider.actual = "Completed"
        second = dict(CANDIDATE, candidate_id="project-bbbbbbbbbbbb")
        bad, current = observe(second)
        (self.manager.root / (bad + ".json")).write_text("{}", encoding="utf-8")
        self.assertIsNone(self.manager.find_verified(**current))
        self.assertEqual(self.manager.find_verified(**old), first)
        self.provider.actual = "Cancelled"
        fresh, current = observe(second)
        self.assertEqual(self.manager.find_verified(**current), fresh)

    def test_prelease_interruption_and_reset(self):
        config = {"candidate": CANDIDATE, "build": SHA, "artifact_sha256": SHA}
        identity = n.test_identity(self.p, self.checks[0])
        with patch.object(n, "manager", return_value=self.manager), patch.object(n, "environment", return_value=config):
            initial = n.run_review(self.cfg, self.root, CANDIDATE, final=True)
            other = dict(CANDIDATE, candidate_id="project-bbbbbbbbbbbb")
            with patch.object(self.provider, "reset", side_effect=RuntimeError("reset failed")):
                rows = n.run_review(self.cfg, self.root, other, final=True)
            self.assertEqual([r["status"] for r in rows], ["passed", "unavailable"])
            self.assertFalse(n.release_ready(self.cfg, self.root, other, rows))
            attempt = self.manager.begin_attempt("test", "web", CANDIDATE, identity, self.checks[0]["actions"])
            self.assertFalse(n.release_ready(self.cfg, self.root, CANDIDATE, initial))
            self.manager.unlock(attempt[1])  # process exit
            self.manager.recover()
            self.assertFalse(n.release_ready(self.cfg, self.root, CANDIDATE, initial))
            fresh = n.run_review(self.cfg, self.root, CANDIDATE, final=True)
            self.assertTrue(n.release_ready(self.cfg, self.root, CANDIDATE, fresh))

    @unittest.skip("Historical v0.3.x compiled-plan route; run with its pinned release")
    def test_onboarding_generates_targeted_profile(self):
        sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools"))
        import onboard
        from copy import deepcopy
        plan = json.loads((Path(__file__).resolve().parents[2] / "supervisor/tests/fixtures/legacy-plan.json").read_text(encoding="utf-8"))
        base = plan["requirements"][0]
        task = plan["tasks"][0]
        check = next(iter(plan["checks"].values()))
        plan["requirements"], plan["tasks"], plan["checks"] = [], [], {}
        for rid in ("audio", "display", "shared", "future"):
            plan["requirements"].append(dict(base, id=rid, text=rid + " works"))
            plan["checks"][rid] = deepcopy(check)
            plan["tasks"].append(dict(task, id="T-" + rid, requirement_ids=[rid], criteria=[rid + " works"],
                scope=[rid + ".html"], dependencies=["T-shared"] if rid in ("audio", "display") else []))
        plan["native_web_runtime"] = "static"
        plan["native_checks"] = [dict(x, paths=[x["id"] + ".html"],
            fixture_state={"version": "1", "paths": ["shared.html"], "reset": "web_context"}) for x in self.checks]
        plan["qa_dependencies"] = {rid: {"paths": [rid + ".html"], "complete": True,
            "depends_on": ["shared"] if rid in ("audio", "display") else []}
            for rid in ("audio", "display", "shared", "future")}
        install = self.root / "install"
        install.mkdir()
        (install / "capabilities.json").write_text(json.dumps({"manifest_version": setup.MANIFEST["version"],
            "registered": {"static_web": {"runtime": {"fixture": True}, "verified": True}}}))
        work = self.root / "workspace"
        onboard.init(work)
        onboard.native_root(work, install)
        onboard.dump(work / "agency/plan.json", plan)
        approval = hashlib.sha256((work / "agency/plan.json").read_bytes()).hexdigest()
        onboard.compile_plan(work, approval, None)
        runtime = self.root / "runtime"
        runtime.mkdir()
        (runtime / "python.exe").write_bytes(b"fixture")
        onboard.prepare(work, runtime, codex=sys.executable)
        cfg = json.loads((work / "agency/profile/project.json").read_text())
        self.assertEqual(cfg["change_qa"]["mode"], "targeted")
        required = {r["id"]: r for r in plan["requirements"] if r["id"] != "future"}
        rules = cfg["protected_suite"]["checks"]
        files = {rid + ".html": "1" for rid in ("audio", "display", "shared", "future")}
        audio = dict(files, **{"audio.html": "2"})
        impact = change_qa.select(cfg, required, rules, files, audio)
        self.assertEqual(impact["impacted"], ["audio"])
        self.assertEqual(change_qa.select(cfg, required, rules, files,
            dict(files, **{"shared.html": "2"}))["impacted"], ["audio", "display", "shared"])
        self.assertTrue(change_qa.select(cfg, required, rules, files, dict(files, **{"unknown": "1"}))["fallback"])
        config = {"candidate": CANDIDATE, "build": SHA, "artifact_sha256": SHA}
        with patch.object(n, "manager", return_value=self.manager), patch.object(n, "check_capability"), \
             patch.object(n, "environment", return_value=config):
            self.assertEqual(cfg["native_qa"]["checks"][0]["fixture_state"], plan["native_checks"][0]["fixture_state"])
            initial = n.run_review(cfg, self.root, CANDIDATE, final=True, files=files, definitions=required)
            self.assertEqual(len(initial), 2)
            candidate = dict(CANDIDATE, candidate_id="project-bbbbbbbbbbbb")
            rows = n.run_review(cfg, self.root, candidate, impact=impact, files=audio, definitions=required)
            self.assertEqual([r["status"] for r in rows], ["passed", "deferred"])
            self.assertEqual((rows[0]["applicable_count"], rows[0]["selected_count"],
                              rows[0]["executed_count"], rows[0]["reused_count"]), (2, 1, 1, 0))
            final = n.run_review(cfg, self.root, candidate, final=True, files=audio, definitions=required)
            self.assertTrue(n.release_ready(cfg, self.root, candidate, final, required))
        self.assertFalse(change_qa.initial_policy({"requirements": [{"id": "x"}],
            "native_checks": [{"requirements": ["x"], "paths": ["x.py"]}]})["requirements"]["x"].get("complete", False))
        for name, commands in (("full", {"test_commands": [[str((runtime / "python.exe").resolve()), "-c", "pass"]],
                                         "change_qa": {"mode": "full"}}), ("legacy", None)):
            other = self.root / name
            onboard.init(other)
            scenario = deepcopy(plan)
            if commands is None:
                scenario.pop("native_checks")
                scenario.pop("native_web_runtime", None)
            onboard.dump(other / "agency/plan.json", scenario)
            digest = hashlib.sha256((other / "agency/plan.json").read_bytes()).hexdigest()
            onboard.compile_plan(other, digest, None)
            command_file = None
            if commands:
                onboard.native_root(other, install)
                command_file = other / "agency/commands.json"
                onboard.dump(command_file, commands)
            onboard.prepare(other, runtime, commands=command_file, codex=sys.executable)
            profile = json.loads((other / "agency/profile/project.json").read_text())
            if commands:
                self.assertEqual(profile["change_qa"]["mode"], "full")
            else:
                self.assertNotIn("native_qa", profile)
                self.assertNotIn("change_qa", profile)

    def test_setup_interruption_and_enrolled_probe(self):
        import base64
        import contextlib
        import io
        root = self.root / "install"
        args = ["install", "--root", str(root), "--authorize", "--accept-licenses"]
        report = {"supported": True, "host": "windows", "capabilities": {
            "docker": {"available": True}, "docker_cli": {"available": True}}}
        with patch.object(setup, "diagnostics", return_value=report), \
             patch.object(setup, "browser", return_value={"image": "sha256:" + SHA, "verified": True}), \
             patch.object(setup, "verification_identity", return_value=SHA), \
             patch.object(setup, "static_browser", side_effect=KeyboardInterrupt), \
             contextlib.redirect_stdout(io.StringIO()):
            setup.main(args + ["--components", "web"])
            with self.assertRaises(KeyboardInterrupt):
                setup.main(args + ["--components", "static_web"])
        registered = json.loads((root / "capabilities.json").read_text())
        self.assertIn("web", registered["registered"])
        self.assertNotIn("static_web", registered["registered"])
        self.assertIn("static_web", registered["unavailable"])
        with patch.object(setup, "diagnostics", return_value=report), \
             patch.object(setup, "static_browser", return_value={"verified": True}), \
             patch.object(setup, "verification_identity", return_value=SHA), \
             contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(setup.main(args + ["--components", "static_web"]), 0)
        folder = root / "enrollment/ios"
        folder.mkdir(parents=True)
        (folder / "endpoint.json").write_text(json.dumps({"host": "mac"}))
        raw = b"controlled fixture"
        with patch("native_qa.remote.Node") as node:
            node.return_value.request.return_value = {"artifact": base64.b64encode(raw).decode(),
                                                       "sha256": hashlib.sha256(raw).hexdigest()}
            probe = setup.enrolled_probe(root, "ios", None)
        self.assertEqual(probe["config"]["artifact_sha256"], hashlib.sha256(raw).hexdigest())
        from native_qa.enrollment import validate_app
        self.assertEqual(validate_app("ios", {"bundle": "org.example"}), {"bundle": "org.example"})
        with self.assertRaises(ValueError):
            validate_app("linux", {"extension": "AppImage", "executable": "../escape"})
