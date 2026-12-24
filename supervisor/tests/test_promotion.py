"""Promotion and stage inventory checks on disposable files only."""
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import agency


class PromotionTests(unittest.TestCase):
    def test_collision_is_rejected_before_any_original_file_changes(self):
        with tempfile.TemporaryDirectory(prefix="promotion collision ") as directory:
            root = Path(directory)
            source, stage, cycle = root / "source", root / "stage", root / "cycle"
            for p in (source, stage, cycle):
                p.mkdir()
            (source / "a.py").write_text("old\n", encoding="utf-8")
            # Simulate a file excluded by the original repository inventory.
            (source / "z.py").write_text("user work\n", encoding="utf-8")
            (stage / "a.py").write_text("new\n", encoding="utf-8")
            (stage / "z.py").write_text("replacement\n", encoding="utf-8")
            base = {"source_id": "old", "tree_id": "old", "candidate_id": "old",
                    "files": {"a.py": agency.sha_file(source / "a.py")}}
            target = {"source_id": "new", "tree_id": "new", "candidate_id": "new",
                      "files": {n: agency.sha_file(stage / n) for n in ("a.py", "z.py")}}
            cfg = {"mode": "fixture", "source_root": str(source)}
            with patch.object(agency, "snapshot", return_value=base), self.assertRaises(agency.AgencyError):
                agency.promote(cfg, {"active": {}}, root, cycle, base, target, stage,
                               {"scope": ["a.py", "z.py"]}, None, lambda: False)
            self.assertEqual((source / "a.py").read_text(encoding="utf-8"), "old\n")
            self.assertEqual((source / "z.py").read_text(encoding="utf-8"), "user work\n")
            self.assertFalse((cycle / "promotion.json").exists())

    def test_hidden_stage_cache_is_rejected(self):
        with tempfile.TemporaryDirectory(prefix="stage inventory ") as directory:
            root = Path(directory)
            (root / "calc.py").write_text("value = 1\n", encoding="utf-8")
            cache = root / "__pycache__"
            cache.mkdir()
            (cache / "calc.pyc").write_bytes(b"unrecorded")
            with self.assertRaises(agency.AgencyError):
                agency.snapshot({"mode": "fixture", "source_root": str(root), "_staged": True})


if __name__ == "__main__":
    unittest.main()
