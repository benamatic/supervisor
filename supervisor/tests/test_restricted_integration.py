"""Focused contracts for owned scratch and native transfer diagnostics."""
import hashlib
import io
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import project_scratch
from native_qa import remote
from native_qa.guest_build import safe_diagnostic


class ScratchTests(unittest.TestCase):
    def test_owned_disposal_and_forgery(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp).resolve()
            for name in ("scratch", "source", "state"):
                (base / name).mkdir()
            config = {"source_root": str(base / "source"), "state_dir": str(base / "state"),
                      "project_qa": {"scratch_root": str(base / "scratch")}}
            evidence = base / "state" / "runs" / "cycle-000001-12345678" / "evidence"
            path = project_scratch.allocate(config, evidence, "test_commands-0")
            (path / "file").write_text("owned")
            journal, = (evidence / "scratch-ownership").glob("*.json")
            original = journal.read_text()
            forged = json.loads(original)
            forged["inode"] += 1
            journal.write_text(json.dumps(forged))
            with self.assertRaises(ValueError):
                project_scratch.dispose(journal, config, evidence)
            journal.write_text(original)
            self.assertEqual(project_scratch.dispose(journal, config, evidence), 5)
            self.assertFalse(path.exists())
            config["project_qa"]["scratch_root"] = str(base / "source")
            with self.assertRaises(ValueError):
                project_scratch.root_for(config)

    def test_default_workspace(self):
        with tempfile.TemporaryDirectory() as tmp:
            evidence = Path(tmp)
            self.assertEqual(project_scratch.allocate({}, evidence, "test"), evidence / "project-worker-test")


    def test_locked_restore_uses_owned_boundary(self):
        import os
        import project_runner
        from inventory import sha
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp).resolve()
            for name in ("source", "state", "runtime", "scratch", "cache"):
                (base / name).mkdir()
            (base / "runtime/dotnet.exe").write_bytes(b"fixture")
            cycle = base / "state/runs/cycle-000001-12345678"
            stage, evidence = cycle / "stage", cycle / "evidence"
            stage.mkdir(parents=True)
            evidence.mkdir()
            (stage / "project.csproj").write_text("fixture")
            config = {"source_root": str(base / "source"), "state_dir": str(base / "state"),
                      "execution_worker": {"root": str(base / "runtime")},
                      "project_qa": {"scratch_root": str(base / "scratch")},
                      "test_commands": [["dotnet.exe", "build", "project.csproj"]],
                      "locked_dependencies": [{"directory": ".", "kind": "dotnet",
                          "inputs": {"project.csproj": sha(stage / "project.csproj")},
                          "cache": str(base / "cache"), "cache_manifest": "unused", "cache_sha256": "unused"}]}
            target = {"source_id": "test", "tree_id": "test"}
            plan = {"candidate": target, "task_id": "test",
                    "configuration_sha256": project_runner.check_configuration(config),
                    "files": {"project.csproj": sha(stage / "project.csproj")},
                    "commands": {"test_commands-0": config["test_commands"][0]}}
            (evidence / "project-qa-plan.json").write_text(json.dumps(plan))
            calls = []
            def worker(argv, **kwargs):
                calls.append((argv, kwargs))
                kwargs["log"].write_text("fixture")
                return 0
            env = {"AGENCY_STAGE": str(stage), "AGENCY_SOURCE_ID": "test",
                   "AGENCY_TREE_ID": "test", "AGENCY_TASK_ID": "test"}
            with patch.dict(os.environ, env), patch.object(project_runner, "runtime", return_value=base / "runtime"), \
                 patch.object(project_runner, "verify_inventory", return_value=base / "cache"), \
                 patch.object(project_runner.isolated_worker, "run", side_effect=worker):
                project_runner.run(config, "test_commands-0", 30)
            self.assertEqual(len(calls), 2)
            self.assertIn("--locked-mode", calls[0][0])
            self.assertIn("--no-restore", calls[1][0])
            self.assertEqual(calls[0][1]["boundary_dir"], evidence / "worker-boundaries")
            self.assertEqual(calls[0][1]["directory_metadata"], [base / "scratch"])
            self.assertEqual(calls[0][1]["scratch"], calls[1][1]["scratch"])


class Response(io.BytesIO):
    status = 200
    def __init__(self, data, content_type):
        super().__init__(data)
        self.content_type = content_type
    def getheader(self, name, default=""):
        return self.content_type if name == "Content-Type" else default


class Connection:
    def __init__(self, response):
        self.response = response
        self.closed = False
    def request(self, *args, **kwargs):
        pass
    def getresponse(self):
        return self.response
    def close(self):
        self.closed = True


class NativeTests(unittest.TestCase):
    def test_error_and_binary_transfer(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source = root / "source"
            source.write_bytes(b"input")
            endpoint = dict(host="local", port=1, server_name="local", ca="ca", cert="cert", key="key")
            for content_type in ("application/json", ""):
                conn = Connection(Response(b'{"ok":false,"error":"child exit 7"}', content_type))
                with patch.object(remote, "Connection", return_value=conn), patch.object(remote.ssl, "create_default_context") as context:
                    with self.assertRaisesRegex(RuntimeError, "child exit 7"):
                        remote.Node(endpoint, "windows").upload(source, {"operation": "build"}, root / "out")
                self.assertTrue(conn.closed)
                self.assertFalse((root / "out").exists())
            artifact = b"verified artifact"
            header = json.dumps({"sha256": hashlib.sha256(artifact).hexdigest()}).encode()
            conn = Connection(Response(len(header).to_bytes(4, "big") + header + artifact, "application/octet-stream"))
            with patch.object(remote, "Connection", return_value=conn), patch.object(remote.ssl, "create_default_context"):
                remote.Node(endpoint, "windows").upload(source, {"operation": "build"}, root / "out")
            self.assertEqual((root / "out").read_bytes(), artifact)

    def test_diagnostic_redaction(self):
        result = safe_diagnostic({"exit_code": 7, "stderr": "compiler failed\npassword=secret"})
        self.assertIn("compiler failed", result)
        self.assertNotIn("secret", result)
        self.assertIn("7", result)


if __name__ == "__main__":
    unittest.main()
