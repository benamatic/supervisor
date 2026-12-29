"""Focused final desktop batching and call-budget checks."""
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import Mock, patch

from supervisor import qa_batch, final_qa, functional_qa as qa, project_contract as cc
from native_qa import integration, readiness


class GroupChecks(TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        (self.root/"evidence").mkdir()
        self.rows = [dict(id=name,target_key="windows",target=dict(platform="windows",capability="native"),
                          expected="See "+name) for name in ("Draft","Saved","Cancel")]
        self.assignment = dict(schema_version=1,project_id="project",assignment_id="assignment",
            operation_id="op",contract_sha256="a"*64,sprint_id=None,candidate_manifest_sha256="b"*64,
            criteria=self.rows,test_scope={},delivery={})
        self.runtime = SimpleNamespace(cycle=self.root,should_stop=lambda:False,operator_stop=lambda:False,
            config=dict(state_dir=str(self.root),native_qa=dict(project="test",install_root=str(self.root),
                        builds=dict(windows={}),checks=[])),invoke=Mock(),calls=0)
        self.cases = [dict(case_id=f"case-{i}",program=dict(coverage="complete",
            requires_interaction=True,reason="check",steps=[
                dict(verb="click",label="Open",value=""),dict(verb="expect",label="",value=r["id"])]))
            for i,r in enumerate(self.rows)]

    def test_group(self):
        rt=self.runtime
        def plan(role,schema,prompt,packet):
            self.assertEqual(schema,"qa_batch")
            rt.calls+=1
            return dict(cases=list(reversed(self.cases)))
        rt.invoke.side_effect=plan
        def measure(assignment,check,runtime,rows,*,dynamic_scenario):
            row,=rows
            self.assertEqual(dynamic_scenario["steps"][-1]["value"],row["id"])
            if row["id"]=="Saved":
                raise ValueError("missing control")
            return [qa._row(row,"passed","measured",[])]
        with patch.object(readiness,"verify") as ready,patch.object(integration,"check_capability"), \
             patch.object(qa,"_run_native",side_effect=measure) as replay, \
             patch.object(qa,"validate_result",side_effect=lambda a,result,r:result):
            result=final_qa.execute(self.assignment,rt)
        ready.assert_called_once()
        rt.invoke.assert_called_once()
        self.assertEqual(replay.call_count,3)
        self.assertEqual([r["status"] for r in result["results"]],["passed","blocked","passed"])
        report=cc.read_json(self.root/"evidence"/"desktop-batch.json")
        self.assertEqual(report["planner_and_review_invocations"],1)
        self.assertIn("missing control",report["cases"][1]["reason"])

    def test_assistance_enabled_during_script(self):
        from contextlib import ExitStack
        from supervisor import qa_activity
        program = self.cases[0]["program"]
        row = self.rows[0]
        def replay(*args, **kwargs):
            if not qa_activity.enabled(self.runtime.config):
                qa_activity.configure(self.runtime.config, self.root, dict(
                    enabled=True, revision=qa_activity.preference(self.runtime.config)[1]["revision"]))
                raise TimeoutError("Desktop OCR timed out")
            return [qa._row(row, "passed", "measured", [])]
        with ExitStack() as stack:
            stack.enter_context(patch.object(final_qa, "desktop_context", return_value=({}, {})))
            launch = stack.enter_context(patch.object(final_qa, "fresh_desktop"))
            self.runtime.invoke.return_value = dict(diagnosis="Wait for repaint before checking", steps=[
                program["steps"][0], dict(verb="wait",label="",value="1"), program["steps"][1]])
            measure = stack.enter_context(patch.object(qa, "_run_native", side_effect=replay))
            with ExitStack() as case:
                result = final_qa.run_program(self.assignment, self.runtime, row, {}, case, None, program)
            launch.assert_not_called()
            self.runtime.invoke.assert_called_once()
            args = self.runtime.invoke.call_args.args
            self.assertEqual(args[1], "qa_assisted")
            self.assertEqual(args[-1]["diagnostic"], "Desktop OCR timed out")
            self.assertEqual(measure.call_args.kwargs["dynamic_scenario"]["steps"][1]["verb"], "wait")
            self.assertEqual(measure.call_count, 2)
            self.assertEqual(result["status"], "passed")

    def test_failed_then_missing_then_passed(self):
        self.runtime.invoke.return_value = dict(cases=[self.cases[2], self.cases[0]])
        attempted = []
        def measure(assignment, check, runtime, rows, *, dynamic_scenario):
            row, = rows
            attempted.append(row["id"])
            status = "failed" if row == self.rows[0] else "passed"
            return [qa._row(row, status, "measured", [])]
        with patch.object(readiness, "verify"), patch.object(integration, "check_capability"), \
             patch.object(qa, "_run_native", side_effect=measure):
            result = qa_batch.execute(self.assignment, self.runtime, [(r,{}) for r in self.rows])
        self.assertEqual(attempted, ["Draft", "Cancel"])
        self.assertEqual([result[qa._target_key(r)]["status"] for r in self.rows],
                         ["failed", "blocked", "passed"])

    def test_duplicate_and_preflight(self):
        self.runtime.invoke.return_value=dict(cases=[self.cases[0]]*3)
        pairs=[(r,{}) for r in self.rows]
        with patch.object(readiness,"verify") as ready,patch.object(qa,"_run_native") as replay:
            result=qa_batch.execute(self.assignment,self.runtime,pairs)
            self.assertTrue(all(r["status"]=="blocked" for r in result.values()))
            self.runtime.invoke.reset_mock()
            ready.side_effect=ValueError("no environment")
            result=qa_batch.execute(self.assignment,self.runtime,pairs)
            self.assertTrue(all("no environment" in r["observed"] for r in result.values()))
            self.runtime.invoke.assert_not_called()
            replay.assert_not_called()

    def test_exact_checks_skip_selection(self):
        catalogue={"native:one":dict(id="native:one",requirements=[r["id"] for r in self.rows],
                                    platform="windows",method="native")}
        req=qa._pinned_request(self.assignment,self.runtime,catalogue)
        self.assertEqual(len(req["observations"]),1)
        self.assertEqual(len(req["observations"][0]["criterion_keys"]),3)
        catalogue["native:one"]["requirements"].pop()
        self.assertIsNone(qa._pinned_request(self.assignment,self.runtime,catalogue))
        self.runtime.invoke.assert_not_called()

    def test_guest_kit_must_be_pinned(self):
        from native_qa import windows_source
        import os
        path = self.root/"kit.zip"
        path.write_bytes(b"changed")
        with patch.dict(os.environ, SUPERVISOR_QA_WINDOWS_KIT=str(path),
                        SUPERVISOR_QA_WINDOWS_KIT_SHA256="0"*64):
            with self.assertRaisesRegex(ValueError, "changed"):
                windows_source.kit_digest()

    def test_uncertain_input_is_not_retried(self):
        from supervisor.desktop_tools import StaleFrame
        tools = Mock()
        tools.input.side_effect = [StaleFrame("changed before input"), TimeoutError("uncertain delivery")]
        steps = self.cases[0]["program"]["steps"]
        cases = [dict(id="open",steps=steps),dict(id="later",steps=steps)]
        result = qa_batch.observe_sequence(tools,cases)
        self.assertEqual([c["status"] for c in result],["blocked","blocked"])
        self.assertEqual(tools.input.call_count,2)
        self.assertIn("uncertain", result[0]["reason"])
        self.assertIn("Prerequisite", result[1]["reason"])

    def test_failed_provider_is_checked_once_across_groups(self):
        pairs=[(dict(self.rows[0],id=str(index)),{}) for index in range(9)]
        with patch.object(readiness,"verify",side_effect=ValueError("missing desktop")) as ready:
            results=qa_batch.execute(self.assignment,self.runtime,pairs)
        self.assertEqual(len(results),9)
        self.assertTrue(all(r["status"]=="blocked" for r in results.values()))
        ready.assert_called_once()
        self.runtime.invoke.assert_not_called()
