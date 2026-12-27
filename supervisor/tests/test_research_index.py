import hashlib
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import routed


class ResearchIndexTests(unittest.TestCase):
    def test_only_bound_coordinator_index_is_added(self):
        with tempfile.TemporaryDirectory() as directory:
            cycle = Path(directory)
            index = cycle / "evidence" / "requirements-index.json"
            index.parent.mkdir()
            index.write_bytes(b'{"R1": {}}')
            sha = lambda p: hashlib.sha256(Path(p).read_bytes()).hexdigest()
            prior = {"requirements_index": str(index), "requirements_sha256": sha(index)}
            api = Mock(sha_file=sha)
            api.invoke.side_effect = [{"sources": [{"path": str(index)}]}, {}]
            api.record_research.side_effect = RuntimeError("captured")
            with self.assertRaisesRegex(RuntimeError, "captured"):
                routed.investigate_and_synthesize(api, {}, {}, cycle, cycle, {}, cycle, {}, False,
                                                 {}, prior, lambda *args: {}, {"references": []},
                                                 {}, {}, [], {})
            self.assertEqual(api.record_research.call_args.args[3], [str(index)])
            index.write_bytes(b"changed")
            api.invoke.side_effect = [{}, {}]
            api.Rejected = lambda message, **kwargs: RuntimeError(message)
            with self.assertRaisesRegex(RuntimeError, "index changed"):
                routed.investigate_and_synthesize(api, {}, {}, cycle, cycle, {}, cycle, {}, False,
                                                 {}, prior, lambda *args: {}, {"references": []},
                                                 {}, {}, [], {})

