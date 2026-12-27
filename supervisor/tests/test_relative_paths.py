import sys
from pathlib import Path
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from project_scope import canonical_scope, relative_path
from project_commands import working_directories


class RelativePathTests(unittest.TestCase):
    def test_inventory_and_scope_paths(self):
        self.assertEqual(relative_path("src/app.py").as_posix(), "src/app.py")
        for name in ("", "../outside", "/absolute", "C:/outside", "src\\app.py"):
            with self.subTest(name=name), self.assertRaises(ValueError):
                relative_path(name)
        self.assertEqual(canonical_scope([".", "src/", "src/app.py"]), [".", "src/", "src/app.py"])
        for name in (".git/config", "src//app.py", "src/./app.py", "../outside"):
            with self.subTest(name=name), self.assertRaises(ValueError):
                canonical_scope([name])

    def test_command_directories_reject_escape(self):
        config = {"test_commands": [["test"]], "command_working_directories": {"test_commands": ["src"]}}
        self.assertEqual(working_directories(config)["test_commands"], ["src"])
        for name in ("../outside", "C:/outside", "src\\app"):
            config["command_working_directories"]["test_commands"] = [name]
            with self.subTest(name=name), self.assertRaises(ValueError):
                working_directories(config)
