"""Focused approved dependency and derived-acceptance graph checks."""
import sys
from pathlib import Path
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from approved_plan import validate_task_traceability


class ApprovedGraphTest(unittest.TestCase):
    def setUp(self):
        self.tasks = [
            {"id": "build", "dependencies": []},
            {"id": "integrate", "dependencies": ["build"]},
            {"id": "accept", "dependencies": ["integrate"], "verification_only": True},
        ]
        self.req = [{"id": "D", "derived_from": ["A"]}, {"id": "A"}]
        self.definitions = {r["id"]: r for r in self.req}
        self.owners = {"D": [self.tasks[0]], "A": [self.tasks[2]]}
        self.checks = {"D": {"deferred": True}, "A": {"blocked": "External provider"}}

    def validate(self):
        validate_task_traceability({}, self.req, self.tasks, self.owners, self.definitions, self.checks)

    def test_transitive_ownership(self):
        self.validate()
        self.tasks[2]["dependencies"] = []
        with self.assertRaisesRegex(ValueError, "must follow"):
            self.validate()

    def test_unknown_and_cyclic_dependencies(self):
        for dependency in ("missing", "accept"):
            with self.subTest(dependency=dependency):
                self.tasks[0]["dependencies"] = [dependency]
                with self.assertRaisesRegex(ValueError, "Unresolved dependency or cycle"):
                    self.validate()
