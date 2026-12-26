"""Focused cohort checks for the manager projection."""
import sys
from pathlib import Path
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from kpi_projection import project
from queue_measurements import observe


class CohortTest(unittest.TestCase):
    def test_original_matrix_requires_all_platforms_and_excludes_derived_engineering(self):
        contract = {"sha256": "plan", "plan": {
            "requirements": [{"id": "A"}, {"id": "A:windows", "platform_origin": "A"},
                             {"id": "E", "derived_from": ["A"]}],
            "adoption": {"requirements": {rid: {"kind": "confirmed" if rid != "E" else "inferred",
                                                  "refs": ["client-acceptance-matrix"]}
                                           for rid in ("A", "A:windows", "E")}},
            "live_requirements": {"A": ["linux"], "A:windows": ["windows"]}}}
        requirements = [{"id": rid, "status": "delivered"} for rid in ("A", "A:windows", "E")]
        matrix = [{"criterion": "A", "platform": "linux", "status": "verified"},
                  {"criterion": "A:windows", "platform": "windows", "status": "awaiting_verification"}]
        tasks = [{"id": "T", "requirements": ["A"]}]
        result = project([], requirements, tasks, {}, matrix=matrix, contract=contract, scope={"task": "T"})
        metrics = {m["id"]: m for m in result["metrics"]}
        self.assertEqual(result["scope_filters"], {"task": "T"})
        self.assertEqual((metrics["matrix_original_coverage"]["numerator"], metrics["matrix_original_coverage"]["denominator"]), (0, 1))
        self.assertEqual((metrics["matrix_platform_coverage"]["numerator"], metrics["matrix_platform_coverage"]["denominator"]), (1, 2))
        self.assertEqual(metrics["derived_engineering_coverage"]["numerator"], 1)
        self.assertEqual(len(result["scorecard"]["categories"]), 4)
        self.assertEqual(result["scorecard"]["identity"]["plan_sha256"], "plan")
        matrix[1]["status"] = "verified"
        accepted = project([], requirements, tasks, {}, matrix=matrix, contract=contract)
        self.assertTrue(accepted["approved_coverage"]["originals"][0]["verified"])

    def test_fresh_and_retained_effort(self):
        attempts = [dict(id="a", status="accepted", finished="2026-12-25T00:00:00Z")]
        checks = [
            dict(status="pass", worker_record_sha256="fresh", seconds=2,
                 host_batch_id="cycle/batch", host_batch_seconds=4),
            dict(status="pass", worker_record_sha256="old", seconds=8, reused=True,
                 host_stem="prior", host_batch_seconds=9),
            dict(status="pass", worker_record_sha256="old", seconds=8, reused=True),
        ]
        metrics = {m["id"]: m for m in project(attempts, [], [], {"a": {"checks": checks}})["metrics"]}
        self.assertEqual(metrics["check_seconds"]["value"], 2)
        self.assertEqual(metrics["retained_check_seconds"]["value"], 8)
        self.assertEqual(metrics["host_batch_seconds"]["value"], 4)
        self.assertEqual(metrics["retained_check_receipts"]["value"], 1)

    def test_observed_blocker_intervals(self):
        state = {}
        observe(state, [{"id": "T1", "kind": "resource"}], "2026-12-25T00:00:00Z")
        observe(state, [], "2026-12-25T00:01:00Z")
        result = project([], [], [], {}, state=state, since="2026-12-25T00:00:30Z")
        metric = next(m for m in result["metrics"] if m["id"] == "queue_resource")
        self.assertEqual(metric["value"], 30)
        self.assertEqual(metric["coverage"], "partial")

    def test_dimension_filters_apply_to_usage_and_cost(self):
        calls = [
            {"attempt": "a", "role": "QA", "model": "one", "cost": 2, "usage": {"input_tokens": 5}},
            {"attempt": "a", "role": "Engineer", "model": "two", "cost": None, "usage": {}},
        ]
        attempts = [{"id": "a", "status": "accepted", "finished": "2026-12-25T00:00:00Z",
                     "invocations": calls}]
        result = project(attempts, [], [], {}, dimensions={"role": "QA"})
        metrics = {m["id"]: m for m in result["metrics"]}
        self.assertEqual(metrics["cost"]["value"], 2)
        self.assertEqual(metrics["cost"]["denominator"], 1)
        self.assertEqual(metrics["input_tokens"]["value"], 5)
        self.assertEqual(result["invocations"][0]["calls"], 1)
        with self.assertRaises(ValueError):
            project(attempts, [], [], {}, dimensions={"unsupported": "value"})

    def test_task_scope_keeps_revision_history(self):
        attempts = [
            dict(id="a", task="T", revision="v", queue="integration", status="failed",
                 started="2026-12-24T00:00:00Z", finished="2026-12-24T01:00:00Z"),
            dict(id="b", task="T", revision="v", queue="integration", status="accepted",
                 started="2026-12-25T00:00:00Z", finished="2026-12-25T01:00:00Z"),
        ]
        result = project(attempts, [], [{"id": "T", "queue": "integration"}], {},
                         scope={"task": "T", "outcome": "accepted"})
        metrics = {m["id"]: m for m in result["metrics"]}
        self.assertEqual(metrics["retry_rate"]["value"], 100)

    def test_retry_window_and_unknown_usage(self):
        def attempt(identity, status, day, **extra):
            return dict(id=identity, task="T1", revision="rev1", status=status,
                        started=f"2026-12-{day}T00:00:00+00:00",
                        finished=f"2026-12-{day}T01:00:00+00:00", **extra)
        calls = [{"attempt": "b", "role": "QA", "engine": "claude", "provider": "anthropic",
                  "model": "test", "connection": "work", "settings_revision": "r1",
                  "usage": {"input_tokens": 20, "output_tokens": None}, "cost": None}]
        attempts = [attempt("a", "failed", "01"), attempt("sys", "blocked", "02", classification="infrastructure"),
                    attempt("b", "accepted", "03", invocations=calls)]
        requirements = [{"id": "R1", "status": "delivered"}]
        result = project(attempts, requirements, [], {"b": {"checks": [{"status": "pass"}]}},
                         since="2026-12-03T00:00:00Z", until="2026-12-04T00:00:00Z",
                         matrix=[{"criterion": "R1", "status": "verified"}])
        metrics = {m["id"]: m for m in result["metrics"]}
        self.assertEqual(metrics["throughput"]["value"], 1)
        self.assertEqual(metrics["retry_rate"]["value"], 100)
        self.assertIsNone(metrics["cost"]["value"])
        self.assertEqual(metrics["cost_coverage"]["value"], 0)
        self.assertEqual(metrics["input_tokens"]["value"], 20)
        self.assertIsNone(metrics["output_tokens"]["value"])
        self.assertEqual(metrics["criterion_coverage"]["value"], 100)
        self.assertEqual(result["invocations"][0]["connection"], "work")
