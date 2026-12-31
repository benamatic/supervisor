"""Neutral fixtures for the independent verification boundaries."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from supervisor import governance, project_contract as cc, sprint_runtime as sr


class Reliability(unittest.TestCase):
    def test_command_index(self):
        with TemporaryDirectory() as d:
            root = Path(d).resolve()
            (root / "evidence").mkdir()
            events, process = root / "events.jsonl", root / "process.json"
            governance.atomic(process, dict(state="released"))
            api = Mock()
            api.snapshot.return_value = {"files": {"example.py": "d"*64}}
            binding = dict(department="engineering", assignment_id="a")
            rt = sr.Runtime(api, {}, root, root, {}, {}, binding, lambda: False)
            exe = Path(r"C:\Pinned\python.exe")
            check = dict(result="blocked", description="Initialized example.py", command_id="K2")

            def event(i, code):
                command = f"# supervisor-check:K{i}\n& '{exe}' -B -c \"import example\"; exit $LASTEXITCODE"
                return dict(type="item.completed", item=dict(id=f"item_{i}", type="command_execution",
                    command=command, exit_code=code,
                    aggregated_output="_tkinter.TclError: Can't find a usable init.tcl" if code else ""))
            events.write_text("\n".join(json.dumps(event(i, i-1)) for i in (1, 2)))
            record = dict(assignment_id="a", events=sr.file_ref(events), process=sr.file_ref(process),
                          exit_code=0, terminal=True, command_index=sr._command_index(events, "a"))
            invocation = root / "engineering-1.invocation.json"
            governance.atomic(invocation, record)
            with patch.object(sr, "engineering_python", return_value=(exe, [])):
                ref = rt.measure_engineering_check(check, binding)
                row, = cc.read_json(ref["path"])["observed_commands"]
                self.assertEqual((row["event_id"], row["classification"]), ("item_2", "runtime_prerequisite"))
                self.assertTrue(rt.measure_engineering_check(dict(check, command_id="K1", result="passed"), binding))
                for bad in (dict(command_id="K1"), dict(command_id="K3"), dict(result="failed"),
                            dict(result="passed"), dict(description="item_1 example.py")):
                    with self.assertRaises(ValueError):
                        rt.measure_engineering_check({**check, **bad}, binding)
                with self.assertRaises(ValueError):
                    rt.measure_engineering_check(check, dict(assignment_id="stale"))
                record["command_index"]["item_2"]["event_sha256"] = "c"*64
                governance.atomic(invocation, record)
                with self.assertRaises(ValueError):
                    rt.measure_engineering_check(check, binding)
                events.write_text(events.read_text() + "\n" + json.dumps(event(2, 1)))
                with self.assertRaises(ValueError):
                    sr._command_index(events, "a")
                with self.assertRaises(ValueError):
                    rt.measure_engineering_check(check, binding)

    def test_command_plan(self):
        from supervisor import qa_commands as commands
        rows = [dict(id=k, target=dict(platform="any", capability="cli"), target_key="k",
                     expected="Invalid value exits with code 2") for k in ("first", "second")]
        header = dict(assignment_id="a", schema_version=1, project_id="p", operation_id="op",
                      sprint_id=None, candidate_manifest_sha256="c"*64, contract_sha256="d"*64)
        control = dict(arguments=["1"], stdout="one\n", stderr="", exit_code=0)
        bad = dict(arguments=["-1"], stdout="Invalid\n", stderr="", exit_code=2)
        cases = [dict(criterion_id=k, script="sample.py", cwd=".", calls=[control,bad],
                      oracle_observation_ids=["criterion:"+k]) for k in ("first", "second")]
        plans = [dict(criterion_id=row["id"], expected_sha256=governance.digest(row),
                      required_observations=[dict(id="criterion:"+row["id"])], requires_change=True,
                      independent_trace=False, target_key="k", literals=["Invalid"]) for row in rows]
        with TemporaryDirectory() as d:
            path = Path(d)/"plan.json"
            governance.atomic(path, dict(schema_version=3, criteria=plans))
            assignment = dict(header, criteria=rows, test_scope=dict(oracle_ref=sr.file_ref(path)))
            rt = SimpleNamespace(config={}, files={"sample.py":"a"*64})
            def compile_rows(items, **changes):
                return commands.compile_request({**header, "cases":items, **changes}, assignment, rt)
            a,b = compile_rows(cases)["observations"]
            self.assertNotEqual(a["criterion_keys"], b["criterion_keys"])
            self.assertEqual(a["steps"][0]["argv"], a["steps"][-1]["argv"])
            self.assertEqual([x["expected"] for x in a["assertions"]], ["one\n","",0,"Invalid\n","",2,"one\n","",0])
            kept = commands._retain_bound_cases(dict(header,cases=cases+[cases[0]]), assignment, rt)
            self.assertEqual(kept["observations"], [b])
            for invalid in (cases[:1], cases[:1]*2, [*cases, cases[0]]):
                with self.assertRaises(ValueError):
                    compile_rows(invalid)
            for changes in (dict(oracle_observation_ids=[]), dict(oracle_observation_ids=["criterion:second"]),
                            dict(oracle_observation_ids=["criterion:first"]*2), dict(calls=[control,control]),
                            dict(calls=[control,dict(bad,exit_code=0)]), dict(calls=[control,dict(bad,stdout="no")]),
                            dict(calls=[control,dict(bad,exit_code=True)]), dict(script="../sample.py")):
                with self.assertRaises(ValueError):
                    compile_rows([dict(cases[0], **changes),cases[1]])
            with self.assertRaises(ValueError):
                compile_rows(cases, candidate_manifest_sha256="e"*64)
            plans[0]["independent_trace"] = True
            governance.atomic(path, dict(schema_version=3, criteria=plans))
            assignment["test_scope"]["oracle_ref"] = sr.file_ref(path)
            with self.assertRaisesRegex(ValueError, "instrumentation"):
                compile_rows(cases)

    def test_timeout_budget(self):
        api = Mock()
        api.snapshot.return_value = {"files": {}}
        rt = sr.Runtime(api, {}, ".", ".", {}, {}, dict(department="qa"), lambda:False)
        rt.cycle = None
        def plan():
            return rt.invoke("qa","qa_command_intent","plan",{})
        timeout = sr.PlanningTimeout("qa-1", {"model":"pinned"})
        rt._invoke_once = Mock(side_effect=[timeout,"ok",timeout])
        self.assertEqual(plan(),"ok")
        self.assertEqual(rt._invoke_once.call_args.kwargs["previous"], timeout.selection)
        with self.assertRaises(sr.ObserverUnavailable):
            plan()
        self.assertEqual(rt._invoke_once.call_count,3)
        rt._retried_timeout = False
        rt._invoke_once = Mock(side_effect=timeout)
        rt.department_seconds = 35
        with self.assertRaises(sr.ObserverUnavailable):
            plan()
        rt._invoke_once.assert_called_once()
        rt._invoke_once = Mock(side_effect=ValueError("Changed evidence"))
        with self.assertRaisesRegex(ValueError, "Changed evidence"):
            plan()
        rt._invoke_once.assert_called_once()

    def test_sessions(self):
        from supervisor import observation_evidence as ev, qa_batch, native_selection as ns
        expected="As user A, save. Switch to user B and save. Return to A and then reopen as B."
        self.assertEqual(ns.account_switches(expected),3)
        read = dict(verb="expect",label="readout:display:1",value="entry")
        switch = dict(verb="click",label="point:1:120",value="")
        steps = [read,switch,read,switch,read,switch,read]
        case = dict(criterion=dict(expected=expected))
        self.assertTrue(qa_batch._session_gap(case, steps[:-2]))
        self.assertFalse(qa_batch._session_gap(case, steps))
        script = dict(steps=steps,local_text_file="roaming:Example/entry.txt")
        qa_batch._preflight(script,dict(guest_ui=dict(profile_switch=True)))
        with self.assertRaises(ValueError):
            qa_batch._preflight(dict(script,steps=steps[:-1]),dict(guest_ui=dict(profile_switch=True)))
        samples = [dict(lease="L",action=-1 if i%2 else i,user_sha256=s*64,
                        screenshot=None if i%2 else str(i),storage="absent",token="exited" if i%2 else "standard")
                   for i,s in enumerate("aabbaab")]
        req = dict(dynamic_desktop=script,profile_samples=samples)
        receipt = dict(assertion_request=req,actions=[{}]*7)
        frames = [dict(screenshot_sha256=str(i)) for i in range(7)]
        self.assertEqual(len(ev.profile_observations(receipt,dict(lease="L"),frames)),7)
        for change in (dict(user_sha256="a"*64),dict(lease="other"),dict(screenshot="stale"),dict(token="exited")):
            req["profile_samples"] = samples[:-1]+[dict(samples[-1], **change)]
            with self.assertRaises(ValueError):
                ev.profile_observations(receipt,dict(lease="L"),frames)

    def test_discovery(self):
        from supervisor import functional_qa as qa, acceptance_planning as ap
        row = dict(id="x", expected="Fresh opening, no Confirmed message appears.",
                   target_key="t", target=dict(platform="web",capability="browser"))
        self.assertEqual(ap.coverage([row,dict(row,id="y")]),{"y":["x"]})
        absent = ap.initial_absences(row,["Confirmed"])
        self.assertEqual(absent,["Confirmed"])
        plan = dict(literals=absent,initially_absent=absent,independent_trace=False,requires_change=False)
        empty = dict(operation="assert",selector="present:Confirmed",operator="equal",expected="false")
        positive = dict(empty,selector="#status",expected="Confirmed")
        click = dict(operation="click", selector="role:button:Send")
        def check(actions):
            qa._behavior_selection(plan,dict(method="browser",actions=actions,
                criterion_keys=[dict(criterion_id="x",target_key="t")]),False)
        check([empty,click,positive])
        for invalid in ([positive], [positive,click,empty], [empty,positive],[empty,click], [click,empty,click,positive]):
            with self.assertRaises(ValueError):
                check(invalid)
        rt = SimpleNamespace()
        assignment = dict(contract_sha256="a",candidate_manifest_sha256="b")
        with TemporaryDirectory() as d:
            path = Path(d)/"native.json"
            reading = dict(passed=True,visible=True,actual_complete=True,actual="Confirmed")
            governance.atomic(path,dict(results=[{},reading,{},reading]))
            qa._remember_interface(rt,assignment,[dict(operation="navigate",path="/"),positive,click,
                                   dict(positive,selector="#other")],sr.file_ref(path))
            hints, = qa._interface_hints(rt,assignment)
            self.assertEqual(hints["controls"],[dict(selector="#status",text="Confirmed")])
            self.assertFalse(qa._interface_hints(rt,dict(assignment,candidate_manifest_sha256="c")))
