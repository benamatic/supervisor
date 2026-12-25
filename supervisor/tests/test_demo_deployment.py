import json
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import demo_deployment
from inventory import sha


class DemoDeploymentTests(unittest.TestCase):
    def test_failed_verification_and_activation_restore_previous(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            source = root / "source"
            source.mkdir()
            file = source / "artifact"
            file.write_text("good")
            destination = root / "deployment"
            old = demo_deployment.deploy(destination, source, {"source_id": "one"},
                                         {"artifact": sha(file)}, lambda _: {"checks": "verified"})
            file.write_text("new")
            with self.assertRaises(ValueError):
                demo_deployment.deploy(destination, source, {"source_id": "two"},
                                       {"artifact": sha(file)}, lambda _: None)
            self.assertEqual(demo_deployment.load_pointer(destination), old)
            def fail_after_activation(*_):
                raise ValueError("activation verification failed")
            with self.assertRaises(ValueError):
                demo_deployment.deploy(destination, source, {"source_id": "three"},
                                       {"artifact": sha(file)}, lambda _: {"checks": "verified"},
                                       post_activate=fail_after_activation)
            self.assertEqual(demo_deployment.load_pointer(destination), old)
            self.assertEqual(demo_deployment.validate_release(destination, old).joinpath("artifact").read_text(), "good")
            statuses = [json.loads(p.read_text())["status"] for p in destination.rglob("deployment.json")]
            self.assertCountEqual(statuses, ["committed", "rolled_back", "rolled_back"])


if __name__ == "__main__":
    unittest.main()
