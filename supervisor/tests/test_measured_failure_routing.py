import sys
import tempfile
import unittest
from contextlib import ExitStack
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import agency
import codex_access
import failure_reproduction
import isolated_worker
import project_runner
import qa_oversight
import routed


class MeasuredFailureRoutingTests(unittest.TestCase):
    def test_partial_failure_routes_only_after_bound_reproduction(self):
        for mode in ("failure", "partial_pass", "wrong_hash"):
            with self.subTest(mode=mode), tempfile.TemporaryDirectory() as directory, ExitStack() as stack:
                root = Path(directory)
                evidence = root / "evidence"
                evidence.mkdir()
                def artifact(name, value=None):
                    p = evidence / name
                    agency.write_json(p, value or {})
                    return p
                index, check = artifact("index.json"), artifact("check.json")
                artifact("project-qa-plan.json")
                changes, diff = artifact("changes.json"), artifact("changes.patch")
                catalog, local = evidence / "catalog.json", artifact("local.json")
                ref = {"path": str(local), "sha256": agency.sha_file(local), "results": []}
                row = {"requirement_id": "R", "passed": True, "status": "passed", "request": {}}
                for key in ("plan", "worker_record", "log"):
                    p = artifact(key + ".json")
                    row[key], row[key + "_sha256"] = str(p), agency.sha_file(p)
                finding = {"basis": "candidate", "cause": "localized", "requirement_ids": ["R"],
                           "scope": ["module.py"], "criteria": ["Behavior"], "summary": "Measured mismatch",
                           "evidence": [row["plan"], row["worker_record"]]}
                target = {"candidate_id": "c", "source_id": "s", "tree_id": "t", "files": {}}
                checks = {"test_commands": {"path": str(check), "sha256": agency.sha_file(check), "results": []}}
                def invoke(cfg, state, root, cycle, role, packet, stage, stop, **kwargs):
                    prior = packet["prior"]
                    result = {"evidence_sha256": "wrong" if mode == "wrong_hash" else prior["evidence_sha256"],
                              "status": "pass" if mode == "partial_pass" else "fail", "local_requests": [],
                              "criteria": [{"id": "R", "status": "pass" if mode == "partial_pass" else "fail",
                                            "evidence": finding["evidence"], "rationale": "Measured behavior"}],
                              "findings": [] if mode == "partial_pass" else [finding]}
                    agency.write_json(cycle / (kwargs["invocation_label"] + ".result.json"), result)
                    return result
                def mock(obj, name, **kwargs):
                    return stack.enter_context(patch.object(obj, name, **kwargs))
                mock(agency, "invoke", side_effect=invoke)
                mock(agency, "check_unchanged")
                mock(agency, "check_reference_revisions")
                mock(agency, "config_from", return_value={})
                mock(routed, "gate_identity", return_value="gate")
                mock(routed, "build_citation_catalog", return_value=({str(check): agency.sha_file(check),
                     **{row[k]: row[k + "_sha256"] for k in ("plan", "worker_record", "log")}},
                     {str(check)}, set(), {"R": []}, catalog, "", []))
                mock(routed, "assess_criteria", return_value=([{"status": "blocked", "criteria": [{"id": "R", "status": "blocked"},
                     {"id": "X", "status": "blocked"}],
                     "findings": [], "local_requests": [{"requirement_id": "R"}]}], {}, {}, []))
                mock(routed, "observe_with_candidate_reuse", return_value=(ref, [row]))
                receipt = evidence / "candidate-failure-reproduction.json"
                receipt.write_text("{}", encoding="utf-8")
                replay = mock(routed, "reproduce_candidate_finding", return_value=receipt)
                mock(failure_reproduction, "verify_receipt")
                mock(project_runner, "selected_checks", return_value=[])
                mock(project_runner, "check_configuration", return_value="gate")
                mock(project_runner, "runtime")
                mock(isolated_worker, "pending", return_value=False)
                mock(codex_access, "project_check_evidence")
                mock(qa_oversight, "policy", return_value={"mode": "synchronous"})
                mock(qa_oversight, "blocked_paths", return_value=False)
                mock(qa_oversight, "requires_criterion_review", return_value=True)
                mock(routed, "record_verification")
                mock(routed.gov, "discovery")
                admit = mock(routed, "admit_repair", return_value="FIX-1")
                envelope = lambda phase, target, prior: {"prior": prior}
                args = (agency, {"mode": "fixture", "_config_path": "fixture"}, {}, root, root, root, {}, target,
                        target, {"scope": ["."]}, lambda: False, {"R": {"text": "Behavior"}, "X": {"text": "Other"}}, {}, ["R", "X"],
                        False, False, "gate", True, checks, None, True, [], True, {"contract_hash": "contract"},
                        {"changes": str(changes), "diff": str(diff)}, {}, envelope, {"hypothesis": "test"},
                        None, None, "integration", index, agency.sha_file(index))
                if mode == "failure":
                    with self.assertRaisesRegex(agency.Rejected, "Integration routed to FIX-1"):
                        routed.review_candidate(*args)
                    replay.assert_called_once()
                    admit.assert_called_once()
                else:
                    with self.assertRaisesRegex(agency.Rejected, "sufficiency review differs"):
                        routed.review_candidate(*args)
                    replay.assert_not_called()
                    admit.assert_not_called()
