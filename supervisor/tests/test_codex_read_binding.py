import hashlib, importlib.util, json, sys, tempfile, unittest
from pathlib import Path

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
spec=importlib.util.spec_from_file_location("bind_execution",Path(__file__).resolve().parents[2]/"tools/bind_execution.py")
binding=importlib.util.module_from_spec(spec)
spec.loader.exec_module(binding)


class CodexReadBindingTests(unittest.TestCase):
    def test_only_exact_pinned_brief_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            tool = root / "tool"
            tool.mkdir()
            for name in ("brief.md", "contract.json", "binary.exe"):
                (tool / name).write_bytes(name.encode())
            manifest = root / "manifest.json"
            manifest.write_text(json.dumps({p.name: hashlib.sha256(p.read_bytes()).hexdigest()
                                            for p in tool.iterdir()}))
            cfg = {"mode": "project", "codex_read_roots": [], "execution_worker": {"toolchains": [
                {"root": str(tool), "manifest": str(manifest),
                 "manifest_sha256": hashlib.sha256(manifest.read_bytes()).hexdigest()}]}}
            updated = {}
            binding.bind_codex_read_roots(cfg, {}, updated, [str(tool / "brief.md"), str(tool / "contract.json")])
            self.assertEqual(updated["codex_read_roots"], [str(tool / "brief.md"), str(tool / "contract.json")])
            for path in (tool / "binary.exe", tool / ".." / "tool" / "brief.md", root / "manifest.json"):
                with self.subTest(path=path), self.assertRaises(ValueError):
                    binding.bind_codex_read_roots(cfg, {}, {}, [str(path)])
            (tool / "brief.md").write_text("changed")
            with self.assertRaisesRegex(ValueError, "inventory differs"):
                binding.bind_codex_read_roots(cfg, {}, {}, [str(tool / "brief.md")])

    def test_only_append_exact_verified_toolchain(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp).resolve()
            tool=root/"tool";tool.mkdir()
            (tool/"binary").write_bytes(b"pinned")
            manifest=root/"manifest.json"
            manifest.write_text(json.dumps({"binary":hashlib.sha256(b"pinned").hexdigest()}))
            cfg={"mode":"project","codex_read_roots":[str(root/"existing")],
                 "execution_worker":{"toolchains":[{"root":str(tool),"manifest":str(manifest),
                    "manifest_sha256":hashlib.sha256(manifest.read_bytes()).hexdigest()}]}}
            previous={"codex_read_roots":[str(root/"existing")]}
            updated={}
            binding.bind_codex_read_roots(cfg,previous,updated,[str(tool)])
            self.assertEqual(updated["codex_read_roots"],previous["codex_read_roots"]+[str(tool)])
            self.assertEqual(len(previous["codex_read_roots"]),1)
            for invalid in ([],[str(root)],["tool"],[str(tool),str(tool)],[str(tool/".."/"tool")]):
                with self.subTest(invalid=invalid),self.assertRaises(ValueError):
                    binding.bind_codex_read_roots(cfg,previous,{},invalid)
            (tool/"binary").write_bytes(b"changed")
            with self.assertRaisesRegex(ValueError,"inventory differs"):
                binding.bind_codex_read_roots(cfg,previous,{},[str(tool)])
            cfg["codex_read_roots"].append(str(tool))
            with self.assertRaisesRegex(ValueError,"duplicate"):
                binding.bind_codex_read_roots(cfg,previous,{},[str(tool)])
