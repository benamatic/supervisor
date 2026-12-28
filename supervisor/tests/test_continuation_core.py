import unittest

from supervisor import project_contract, sprint_state
from supervisor.blocker_recovery import user_request, validate_user_response


def contract():
    return {"schema_version": 1, "project": {"name": "test", "mode": "new", "current_state": "empty"},
            "objective": "Deliver a local application", "authority": {"local_execution": True},
            "roadmap": [{"id": sid, "goal": sid, "depends_on": deps, "outcomes": [
                {"id": "O" + sid, "outcome": sid, "acceptance": [{"id": "C" + sid, "expected": sid}]}]}
                for sid, deps in (("A", []), ("B", ["A"]), ("C", ["A"]))]}


class ContinuationCoreTests(unittest.TestCase):
    def test_repository_requires_full_git_object_id(self):
        scope = contract()
        repo = {"url": "https://github.com/example/project", "ref": "HEAD"}
        scope["project"]["repository"] = repo
        for size in (40, 64):
            repo["commit"] = "a" * size
            self.assertEqual(project_contract.validate_contract(scope)["project"]["repository"], repo)
        for invalid in ("a" * 39, "a" * 41, "a" * 63, "a" * 65, "z" * 64):
            repo["commit"] = invalid
            with self.assertRaisesRegex(ValueError, "repository/commit"):
                project_contract.validate_contract(scope)

    def test_overlay_preserves_active_and_rejects_cycles_and_stale_revisions(self):
        scope = contract()
        state = {"contract_sha256": project_contract.contract_sha256(scope), "active_sprint_id": "A",
                 "sprints": {s: {"disposition": "ready"} for s in "ABC"}}
        proposal = {"base_revision": 0, "ordered_sprint_ids": ["A", "C", "B"],
                    "added_dependencies": [{"sprint_id": "B", "requires_sprint_id": "C"}]}
        ref = {"path": "proposal", "sha256": "0" * 64}
        sprint_state.revise_execution(scope, state, proposal, ref)
        self.assertEqual(sprint_state.execution_order(scope, state)[0], ["A", "C", "B"])
        with self.assertRaises(ValueError):
            sprint_state.revise_execution(scope, state, proposal, ref)
        with self.assertRaises(ValueError):
            sprint_state.revise_execution(scope, state, {**proposal, "base_revision": 1,
                "ordered_sprint_ids": ["B", "A", "C"]}, ref)

    def test_usage_deduplicates_and_keeps_unknowns(self):
        state = {}
        at = "2026-12-27T00:00:00+00:00"
        counters = {"model_tokens": 12, "cost_usd": None}
        sprint_state.record_usage(state, "one", counters, at)
        sprint_state.record_usage(state, "one", counters, at)
        sprint_state.record_usage(state, "two", {"model_tokens": None}, at)
        self.assertEqual(state["usage"]["totals"]["model_tokens"], 12)
        self.assertEqual(state["usage"]["observability"]["model_tokens"], "partial")
        self.assertIsNone(state["usage"]["totals"]["cost_usd"])
        with self.assertRaises(ValueError):
            sprint_state.record_usage(state, "one", {"model_tokens": 99}, at)

    def test_response_cannot_change_operation(self):
        blocker = {"id": "block", "blocked_operation": {"operation_id": "op"}, "reason": "missing resource"}
        request = user_request(blocker, "a" * 64, "b" * 64,
                               {"requested_input": "Resource reference", "expected_impact": "Retry check"}, ["O"])
        keys = ("request_id", "blocker_id", "contract_sha256", "operation_id",
                "checkpoint_manifest_sha256", "candidate_manifest_sha256")
        response = {k: request[k] for k in keys}
        response.update(response_id="one", answer_or_resource_ref="local-resource")
        validate_user_response(request, response)
        with self.assertRaises(ValueError):
            validate_user_response(request, {**response, "operation_id": "other"})

    def test_unenforceable_limit_blocks_dispatch(self):
        scope = contract()
        scope["authority"]["budget"] = {"model_tokens": 100}
        self.assertIn("reservation", sprint_state.budget_hold(scope, {}, "2026-12-27T00:00:00+00:00"))
