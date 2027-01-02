"""Neutral fixtures for the independent verification boundaries."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from supervisor import governance, project_contract as cc, sprint_runtime as sr


class Reliability(unittest.TestCase):
    def test_visible_output_scope(self):
        from supervisor import engineering, intake_assurance as intake
        from supervisor.tests.test_engineering_plan import definition
        from supervisor.tests.test_onboarding_review import review
        scope = definition()
        result = review(scope, [], [])
        result["criteria"][0]["literals"] = ["Hello"]
        plan = intake.behavior_plan(scope, intake.scope_digest(scope), result,
                                    [dict(kind="request", description="Hello")])
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "oracle.json"
            governance.atomic(path, plan)
            coverage = Path(tmp) / "coverage.json"
            governance.atomic(coverage, dict(entries=result["coverage"]))
            scope["project"]["assurance"] = dict(oracle_ref=sr.file_ref(path),coverage_ref=sr.file_ref(coverage),
                                                   risk_factors=["dependent or delayed acceptance"])
            self.assertEqual(engineering._public_outputs(scope, scope["requirements"]), {"hello":["Hello"]})
            self.assertEqual(engineering._public_outputs(scope, [dict(acceptance=[dict(
                id="exit", expected="Exit successfully")])]), {})
            governance.atomic(path, dict(plan,criteria=[]))
            with self.assertRaisesRegex(ValueError,"changed"):
                engineering._public_outputs(scope, scope["requirements"])
    def test_source_target(self):
        from supervisor.final_qa import _windows_entry
        from native_qa.windows_source import sources
        scope = dict(project=dict(delivery=dict(targets=["src/demo.py"])),authority=dict(local_execution=True))
        for spelling in ("python src/demo.py", "src/demo.py", r".\src\demo.py"):
            self.assertEqual(_windows_entry(spelling,scope), "src/demo.py")
        self.assertIsNone(_windows_entry("other.py",scope))
        with self.assertRaisesRegex(ValueError,"absent"):
            sources(_windows_entry("src/demo.py",scope),{"other.py":"a"*64})
        for text in ("../demo.py", "C:/src/demo.py", "demo.py;exit", "demo.py --arg", "demo"):
            scope["project"]["delivery"]["targets"].append(text)
            self.assertIsNone(_windows_entry(text,scope))
        scope["authority"]["local_execution"] = False
        self.assertIsNone(_windows_entry("src/demo.py",scope))
        self.assertIsNone(_windows_entry("python src/demo.py",scope))

    def test_approved_windows_command(self):
        from supervisor.final_qa import _windows_entry
        scope = dict(project=dict(delivery=dict(targets=["Windows desktop"])),
                     authority=dict(local_execution=True), context=[{"kind":"request"}])
        quote = chr(96)
        with patch("supervisor.intake_assurance.request_messages") as requests:
            requests.return_value = [dict(text=f"Launch {quote}python src/demo.py{quote}.")]
            self.assertEqual(_windows_entry("src/demo.py", scope), "src/demo.py")
            self.assertIsNone(_windows_entry("src/other.py", scope))
            self.assertIsNone(_windows_entry("../src/demo.py", scope))
            scope["project"]["delivery"]["targets"] = ["other.py"]
            self.assertIsNone(_windows_entry("src/demo.py", scope))
            scope["project"]["delivery"]["targets"] = []
            requests.return_value.append(dict(text=f"Run {quote}py other.py{quote}."))
            self.assertIsNone(_windows_entry("src/demo.py", scope))
            requests.return_value = [dict(text="Run python src/demo.py or some other command.")]
            self.assertIsNone(_windows_entry("src/demo.py", scope))

    def test_command_tag_protocol(self):
        schema = cc.read_json(Path(sr.__file__).parent / "schemas" / "engineering_result.json")
        tag = schema["properties"]["checks"]["items"]["properties"]["command_id"]
        for value in ("K1", "S1", "E2", "Z9999"):
            cc._validate(value, tag)
            self.assertEqual(sr._check_script(f"# supervisor-check:{value}\nrun"), (value, "run"))
        for value in ("s1", "S0", "S01", "S10000", "S", "1", "A-1", "AA1"):
            with self.assertRaises(ValueError):
                cc._validate(value, tag)
            self.assertIsNone(sr._check_script(f"# supervisor-check:{value}\nrun")[0])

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
                implied = dict(check, command_id="K1", result="passed", description="Checked behavior")
                self.assertTrue(rt.measure_engineering_check(implied,binding))
                generic = dict(implied, description="Checked behavior through the candidate module.")
                self.assertTrue(rt.measure_engineering_check(generic,binding))
                original = events.read_bytes()
                events.write_bytes(original.replace(b"check:K1", b"check:S1"))
                renamed = dict(record, events=sr.file_ref(events), command_index=sr._command_index(events, "a"))
                governance.atomic(invocation, renamed)
                with self.assertRaisesRegex(ValueError, "actual matching"):
                    rt.measure_engineering_check(generic, binding)
                self.assertTrue(rt.measure_engineering_check(dict(generic, command_id="S1"), binding))
                events.write_bytes(original)
                governance.atomic(invocation, record)
                with patch.dict(api.snapshot.return_value["files"], {"candidate.py":"e"*64}):
                    with self.assertRaises(ValueError):
                        rt.measure_engineering_check(generic,binding)
                for conflict in ("Checked other.py", "Output: unobserved", "Checked other module",
                                 "Checked the candidate module other.py", "Checked the candidate module. Output: no"):
                    with self.assertRaises(ValueError):
                        rt.measure_engineering_check(dict(implied,description=conflict),binding)
                for bad in ("import unrelated", "raise SystemExit(0); import example", "if False: import example"):
                    cmd = event(1,0)["item"]["command"].split("\n",1)[1].replace("import example",bad)
                    self.assertFalse(sr._pinned_python_import(cmd,api.snapshot.return_value["files"],
                        "checked behavior",(exe,[]),"","",named=True,tagged=True))
                # Runner renders adjacent quoted argv fragments, including a shell call block.
                for wrapped in (False, True):
                    body = ("# supervisor-check:K1\n@'\nimport example\nassert 2 \"'!'\"= 1\n"
                            "'@ | & '" + str(exe) + "' -E -s -S -B\nexit \"'$LASTEXITCODE")
                    if wrapped:
                        body = "& {\n" + body + "\n}"
                    item = event(1, 0)
                    item["item"]["command"] = r'"C:\\Tools\\pwsh.exe" -Command "' + body + "'"
                    old = events.read_bytes()
                    events.write_text(json.dumps(item), encoding="utf8")
                    measured = dict(record, events=sr.file_ref(events), command_index=sr._command_index(events,"a"))
                    governance.atomic(invocation, measured)
                    ref = rt.measure_engineering_check(dict(check, command_id="K1",result="passed"),binding)
                    receipt, = cc.read_json(ref["path"])["observed_commands"]
                    self.assertEqual(receipt["event_sha256"],governance.digest(item))
                    self.assertEqual(receipt["command"], item["item"]["command"])
                    events.write_bytes(old)
                    governance.atomic(invocation, record)
                inner = "@'\n# supervisor-check:K1\nimport example\n'@ | & '" + str(exe) + "' -B -\nexit $LASTEXITCODE"
                self.assertEqual(sr._check_script(inner), ("K1",inner))
                for bad in (inner.replace("exit $LASTEXITCODE","exit 0"), inner.replace("python.exe","echo.exe"),
                            inner.replace("# supervisor", "pass\n# supervisor"), "echo " + inner):
                    self.assertIsNone(sr._check_script(bad)[0])
                with self.assertRaises(ValueError):
                    sr._check_script(inner.replace("import", "# supervisor-check:K2\nimport"))
                for invalid in ("Write-Output skip\n", "if ($false) {\n", "function hidden {\n"):
                    self.assertIsNone(sr._check_script(invalid + "# supervisor-check:K1\nrun\n}")[0])
                with self.assertRaises(ValueError):
                    sr._check_script("# supervisor-check:K1\n# supervisor-check:K2\nrun")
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

    def test_source_inspection(self):
        with TemporaryDirectory() as d:
            root = Path(d).resolve()
            (root / "evidence").mkdir()
            events, process = root / "events.jsonl", root / "process.json"
            governance.atomic(process, dict(state="released"))
            api = Mock()
            api.snapshot.return_value = {"files": {"lib/example.py": "d"*64}}
            binding = dict(department="engineering", assignment_id="a")
            rt = sr.Runtime(api, {}, root, root, {}, {}, binding, lambda: False)
            check = dict(result="passed", description="Inspect lib/example.py", command_id="K1",
                         limitation="Source inspection only.")

            def observe(body, *, tagged=True, copies=1, output="", **overrides):
                import shlex
                cmd = r'"C:\\Tools\\pwsh.exe" -Command ' + shlex.quote("# supervisor-check:K1\n" + body)
                if not tagged:
                    cmd = cmd.replace("# supervisor-check:K1\n", "")
                item = dict(type="command_execution", id="item_1", command=cmd, exit_code=0,
                            aggregated_output=output)
                events.write_text("\n".join(json.dumps(dict(type="item.completed",
                    item=dict(item, id=f"item_{i}"))) for i in range(copies)), encoding="utf8")
                record = dict(assignment_id="a", events=sr.file_ref(events), process=sr.file_ref(process),
                              exit_code=0, terminal=True, command_index=sr._command_index(events, "a"))
                governance.atomic(root / "engineering-1.invocation.json", record)
                measured = {**check, **overrides}
                ref = rt.measure_engineering_check(measured, binding)
                return dict(cc.read_json(ref["path"]), measured=measured)

            read = "Get-Content -LiteralPath lib/example.py"
            absolute = 'Get-Content -LiteralPath "' + str(root / "lib/example.py") + '"'
            event, = observe(absolute)["observed_commands"]
            self.assertEqual(event["classification"], "source_inspection")
            for path in (root.parent / "other/lib/example.py", root / "../lib/example.py",
                         root / "lib/example.py:stream", root / "nested/lib/example.py"):
                with self.assertRaises(ValueError):
                    observe('Get-Content -LiteralPath "' + str(path) + '"')
            exe = Path(r"C:\Pinned Runtime\python.exe")
            launch = f"& '{exe}' -E -s -S -B lib/example.py 42; exit $LASTEXITCODE"
            with patch.object(sr, "engineering_python", return_value=(exe, [])):
                both = read + "; " + launch
                event, = observe(both, limitation=None)["observed_commands"]
                self.assertEqual(event["classification"], "passed")
                self.assertEqual(sr._check_script(event["command"]), ("K1", both))
                for bad in (both.replace("Pinned", "Other"), both.replace("$LASTEXITCODE", "0"),
                            both.replace("lib/example.py", "other.py", 1),
                            read + "; " + launch.replace("lib/example.py", "other.py"),
                            both.replace("42", "42; Write-Output ok"), both + "; exit 0"):
                    with self.subTest(bad=bad), self.assertRaises(ValueError):
                        observe(bad)
                with self.assertRaises(ValueError):
                    observe(both, result="failed")
            receipt = observe(read)
            command, = receipt["observed_commands"]
            self.assertEqual(command["classification"], "source_inspection")
            self.assertIn("source inspection only", receipt["scope"])
            self.assertEqual(command["command_id"], "K1")
            untagged = dict(tagged=False,command_id=None)
            event, = observe(read, **untagged)["observed_commands"]
            self.assertEqual(event["classification"], "source_inspection")
            self.assertIn("pwsh.exe",event["command"])
            with self.assertRaisesRegex(ValueError, "Ambiguous"):
                observe(read, **untagged, copies=2)
            for invalid in [dict(description="Read other/example.py"),dict(description="Ran lib/example.py"),
                            dict(limitation=None)]:
                with self.assertRaises(ValueError):
                    observe(read, **untagged, **invalid)
            for bad in ("cat other/example.py", read + "; exit 0", read + " | Out-Null"):
                with self.assertRaises(ValueError):
                    observe(bad)
            for body in (read, read+" | Select-Object -Last 7"):
                receipt = observe(body, limitation=None, output="excerpt")
                self.assertIn("source inspection only", receipt["scope"])
                self.assertEqual(receipt["observed_commands"][0]["classification"], "source_inspection")
            for suffix in (" | Select-Object -Last 3; exit 0", " | Out-Null", " | Select-Object -First $n"):
                with self.assertRaises(ValueError):
                    observe(read + suffix, output="excerpt")
            with self.assertRaises(ValueError):
                observe(read+" | Select-Object -Last 3")
            claim = "Executed the source with a simulated interface"
            receipt = observe(read+" -Raw\nexit $LASTEXITCODE", description=claim, output="source")
            self.assertEqual(receipt["reported_check_description"], claim)
            self.assertFalse(receipt["execution_verified"])
            self.assertEqual(receipt["measured"]["result"], "blocked")
            self.assertIn("Source inspection only", receipt["measured"]["limitation"])
            self.assertEqual(receipt["observed_commands"][0]["classification"], "source_inspection")
            with self.assertRaises(ValueError):
                observe(read+"; exit 0", description=claim, output="source")
            with self.assertRaises(ValueError):
                observe(read+"; exit $LASTEXITCODE", description=claim, output="source", result="failed")
            for bad in (dict(command_id="K2"), dict(description="Ran lib/example.py")):
                with self.assertRaises(ValueError):
                    observe(read, **bad)

    def test_host_runtime_readiness(self):
        import sys
        from supervisor import acceptance_planning as ap, engineering
        rt = SimpleNamespace(config={}, binding=dict(department="engineering", criterion_keys=[]),
                             contract=dict(project=dict(qa_policy="disabled"), authority=dict(local_execution=True)))
        with patch.object(sr, "engineering_python", return_value=(Path(sys.executable), [])):
            snapshot = ap.runtime_status(rt)
            self.assertEqual(snapshot["engineering"]["version"], sys.version.split()[0])
            self.assertEqual(snapshot["model_shell"], "unverified")
        with patch.object(sr, "engineering_python", return_value=None):
            self.assertEqual(ap.runtime_status(rt)["engineering"]["status"], "unavailable")
        rt.config["execution_worker"] = {"runtime": "pinned"}
        blocked = dict(status="blocked", reason="missing tool")
        with patch("execution_readiness.describe", return_value=dict(independent_runner=blocked)) as probe:
            self.assertEqual(ap.runtime_status(rt)["engineering"], blocked)
            probe.assert_called_once_with(rt.config, force=True)
        check = dict(outcome_ids=[], result="not_run", limitation="Runtime only")
        with self.assertRaisesRegex(ValueError, "expected outcome IDs"):
            engineering._validate_outcome_references(check, {"R1"}, {}, rt)

    def test_final_report_binding(self):
        from supervisor.completion import ProfileEvidenceReader
        with TemporaryDirectory() as temp:
            root = Path(temp).resolve()
            cycle = root / "runs" / "cycle-1"
            current = dict(path=str(cycle/"evidence"/"receipt.json"), sha256="a"*64)
            row = dict(id="A", target_key="any", target={"platform": "any"})
            header = dict(assignment_id="qa", schema_version=1, project_id="project", operation_id="test",
                          sprint_id=None, candidate_manifest_sha256="b"*64, contract_sha256="c"*64)
            receipt = dict(header, candidate={"manifest_sha256": "b"*64})
            result = dict(row, status="passed", observed="Hello", observations=[dict(evidence_refs=[current])])
            report = dict(header, status="passed", summary="Measured greeting", results=[result])
            state = dict(processed_results={"qa": {"digest": governance.digest(report)}})
            profile = dict(state_dir=str(root), contract=dict(path=str(root/"contract.json")),
                           approval=dict(path=str(root/"approval.json")))
            def read(item):
                reader = ProfileEvidenceReader(profile, {"context": []})
                return reader.final_observations(state, item, row, current)
            governance.atomic(cycle/"department-result.json", report)
            self.assertEqual(read(receipt), [current])
            for change in (dict(operation_id="other"), dict(sprint_id="unit")):
                with self.assertRaises(ValueError):
                    read(dict(receipt, **change))
            governance.atomic(cycle/"department-result.json", dict(report, summary="Replaced"))
            with self.assertRaisesRegex(ValueError, "admitted"):
                read(receipt)

    def test_local_proof_and_recovery_scope(self):
        from supervisor import functional_qa as qa
        row = dict(id="A", target_key="any", expected="Print total and exit 0")
        link = dict(criterion_keys=[dict(criterion_id="A", target_key="any")])
        with self.assertRaisesRegex(ValueError, "beyond exit"):
            qa._verify_assertion_links([dict(link, source="exit_code")], row)
        with self.assertRaisesRegex(ValueError, "empty substring"):
            qa._validate_pattern(dict(operator="contains", expected=""))
        self.assertFalse(qa._assert_value("any output", "contains", ""))
        step = dict(id="run", cwd=".", argv=["python", "main.py"])
        checks = [dict(link, step_id="run", operator="equals", source=k, expected=v)
                  for k, v in (("exit_code", 2), ("stderr", "Invalid input\n"))]
        scenario = dict(link, method="local_command", steps=[step], assertions=checks)
        plan = dict(independent_trace=False, requires_change=False, literals=["Invalid input"])
        qa._behavior_selection(plan, scenario, False)
        with self.assertRaisesRegex(ValueError, "exact behavioral output"):
            qa._behavior_selection(plan, dict(scenario, assertions=checks[:1]), False)
        self.assertFalse(sr.runtime_prerequisite("Guest prerequisite missing from runtime"))
        self.assertTrue(sr.runtime_prerequisite("Execution resource prerequisite: restricted probe exit 1"))

    def test_component_change_requires_the_same_stream(self):
        from supervisor import functional_qa as qa, qa_python
        def source(calls, stream):
            step = dict(cwd=".", argv=[*qa_python.PREFIX, "lamp", "Lamp", "lit", calls])
            return qa._local_source(step, dict(source=stream), "component")
        before = (0, source("[]", "stdout"), "off")
        after = source('[["activate"]]', "stdout")
        error = source('[["activate"]]', "stderr")
        self.assertFalse(qa._ordered_effect([before, (1, after, "off"), (1, error, "")]))
        self.assertTrue(qa._ordered_effect([before, (1, after, "on")]))

    def test_registered_guest_is_not_a_live_observation(self):
        from supervisor import acceptance_planning, completion
        from supervisor.tests.test_engineering_plan import definition
        scope = definition()
        scope["project"]["qa_policy"] = "verification_required"
        for c in scope["requirements"][0]["acceptance"]:
            c["target"] = dict(platform="windows", capability="native")
        rt = SimpleNamespace(config={}, binding=dict(department="engineering", criterion_keys=[]), contract=scope)
        def status():
            return acceptance_planning.runtime_status(rt)["independent_qa"]["windows"]["status"]
        self.assertEqual(status(), "unavailable")
        rt.config["_registered_guests"] = ["windows"]
        self.assertEqual(status(), "registered")
        rt.config["native_qa"] = dict(builds={"windows": {"provider": "windows_python_source"}})
        self.assertEqual(status(), "configured")
        with patch.object(completion.owner_checks, "valid", return_value=True):
            self.assertFalse(completion._applicable({}, {"status":"owner_checked"}, {}, {"id":"x"}, rt))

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
            error = dict(bad, stdout="", stderr="Invalid\n")
            other = dict(control, arguments=["2"], stdout="two\n")
            mixed = dict(cases[0], calls=[control, other, error])
            self.assertEqual(len(compile_rows([mixed,cases[1]])["observations"][0]["steps"]), 4)
            with self.assertRaises(ValueError):
                compile_rows([dict(mixed, calls=[control, error]), cases[1]])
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
                            dict(calls=[control,dict(bad,exit_code=True)]), dict(script="../sample.py"),
                            dict(cwd=str(Path(d).resolve())), dict(cwd="..")):
                with self.assertRaises(ValueError):
                    compile_rows([dict(cases[0], **changes),cases[1]])
            with self.assertRaises(ValueError):
                compile_rows(cases, candidate_manifest_sha256="e"*64)
            plans[0]["independent_trace"] = True
            governance.atomic(path, dict(schema_version=3, criteria=plans))
            assignment["test_scope"]["oracle_ref"] = sr.file_ref(path)
            with self.assertRaisesRegex(ValueError, "instrumentation"):
                compile_rows(cases)

    def test_independent_command_challenge(self):
        from supervisor import functional_qa as qa, qa_commands as commands, qa_python
        with TemporaryDirectory() as d:
            root = Path(d).resolve()
            (root / "evidence").mkdir()
            stage = root / "stage"
            stage.mkdir()
            echo = stage / "length.py"
            echo.write_text("import sys\nprint(len(sys.argv[1]))\n")
            rt = SimpleNamespace(config=dict(profile_version=2, state_dir=str(root)), cycle=root,
                stage=stage, files={echo.name:sr.file_ref(echo)["sha256"]},
                contract=dict(authority=dict(local_execution=True), project=dict(qa_policy="verification_required")),
                should_stop=lambda: False, remaining=lambda: 400,
                verify_evidence=lambda ref: Path(ref["path"]).is_relative_to(root))
            if not qa_python.available(rt):
                self.skipTest("Requires the Windows base CPython worker")
            row = dict(id="A", target_key="k", target=dict(platform="any", capability="cli"),
                       expected="Reports the number of characters.")
            plan = dict(criterion_id="A", expected_sha256=governance.digest(row), target_key="k",
                        required_observations=[dict(id="criterion:A")], literals=[],
                        requires_change=True, independent_trace=False)
            path = root / "oracle.json"
            governance.atomic(path, dict(schema_version=3, criteria=[plan]))
            task = dict(schema_version=1, assignment_id="a", project_id="p", operation_id="op",
                        contract_sha256="c"*64, sprint_id=None, candidate_manifest_sha256="d"*64,
                        candidate=dict(manifest_sha256="d"*64), criteria=[row],
                        test_scope=dict(oracle_ref=sr.file_ref(path)))
            case = dict(criterion_id="A", script=echo.name, cwd=".", oracle_observation_ids=["criterion:A"],
                        calls=[dict(arguments=[v], stdout=str(len(v))+"\n", stderr="", exit_code=0)
                               for v in ("a","bb")])
            original = commands.compile_case(row, case, {})
            proposal = dict(measurement_id="a"*64, stateless=True, reason="Measure a long argument.",
                probe=dict(arguments=[dict(prefix="", text="a", repeat=5120, suffix="")],
                           stdout="5120\n", stderr="", exit_code=0))
            for change in [dict(measurement_id="b"*64), dict(probe=dict(proposal["probe"], arguments=["a"])),
                           dict(probe=dict(proposal["probe"], arguments=[dict(prefix="",text="xy",repeat=5000,suffix="")]))]:
                with self.assertRaises(ValueError):
                    commands.extend_series(original, "a"*64, {**proposal, **change})
            self.assertIsNone(commands.extend_series(original, "a"*64, dict(proposal, stateless=False)))
            calls = []
            def invoke(role, schema, prompt, task):
                self.assertEqual(role,"qa")
                calls.append(schema)
                if schema == "qa_command_challenge":
                    self.assertIn("more evidence", task["concern"])
                    return dict(proposal, measurement_id=task["measurement_id"])
                measurement, = task["measurements"]
                extra = "prior_concern" in task
                return dict(judgments=[dict(measurement_id=measurement["measurement_id"],
                    obligations=[dict(id="criterion:A", established=extra,
                                      reason="Additional case observed." if extra else "Need more evidence.")])])
            rt.invoke = invoke
            try:
                initial, = qa._measure_scenario(task, original, rt, {}, [row])
                key = qa._target_key(row)
                results = {key:initial}
                qa._judge(task,rt,results,{"A":plan})
                self.assertEqual(calls,["qa_behavior_review","qa_command_challenge","qa_behavior_review"])
                self.assertEqual(results[key]["status"],"passed")
                ref, = results[key]["observations"][0]["evidence_refs"]
                receipt = qa.evidence.verify_receipt(ref,rt)
                steps = receipt["assertion_request"]["scenario"]["steps"]
                self.assertEqual(steps[:2]+steps[-1:],original["steps"])
                self.assertEqual(len(steps[2]["argv"][2]),5120)
                self.assertEqual(len(receipt["worker_refs"]),4)
                self.assertEqual(len(original["steps"]),3)
            finally:
                qa_python.release(rt)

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

    def test_fixed_frame_timeout(self):
        with TemporaryDirectory() as tmp:
            frame = Path(tmp)/"frame.png"
            detail = Path(tmp)/"detail.png"
            frame.write_bytes(b"original")
            detail.write_bytes(b"detail")
            api = Mock()
            api.snapshot.return_value = {"files": {}}
            rt = sr.Runtime(api, {}, ".", ".", {}, {}, dict(department="qa"), lambda:False)
            rt.cycle = None
            rt.readout_frame, rt.detail_frame = str(frame), str(detail)
            timeout = sr.PlanningTimeout("qa-1", {"model":"pinned"})
            def transcribe():
                return rt.invoke("qa", "qa_readout", "Transcribe", {}, transcription=True)
            rt._invoke_once = Mock(side_effect=[timeout, {"text":"value"}, timeout])
            self.assertEqual(transcribe(), {"text":"value"})
            self.assertEqual(rt._invoke_once.call_args.kwargs, dict(previous=timeout.selection, bounded=True))
            with self.assertRaises(sr.ObserverUnavailable):
                transcribe()
            self.assertEqual(rt._invoke_once.call_count, 3)
            for path in (frame, detail):
                rt._retried_timeout = False
                def replace(*args, **kwargs):
                    path.write_bytes(b"other")
                    raise timeout
                rt._invoke_once = Mock(side_effect=replace)
                with self.assertRaisesRegex(ValueError, "Changed transcription"):
                    transcribe()
                rt._invoke_once.assert_called_once()
            rt.point_reference = "pre-click"
            with self.assertRaisesRegex(ValueError, "blind"):
                transcribe()
            rt._invoke_once = Mock(side_effect=timeout)
            with self.assertRaises(sr.PlanningTimeout):
                rt.invoke("qa", "qa_readout", "Check point", {})
            rt._invoke_once.assert_called_once_with("qa", "qa_readout", "Check point", {})

    def test_clean_guest_setup(self):
        from supervisor import qa_batch
        case = dict(criterion=dict(expected="Start with a saved draft. Launch, edit and relaunch."))
        read = dict(verb="expect", label="readout:display:1", value="5")
        save = dict(verb="click", label="Store", value="")
        close = dict(save, label="Finish")
        launch = dict(save, label="point:1:1")
        session = [save, read, close, launch, read]
        for steps in ([read], session, [read, launch, read]+session, [save, launch]+session,
                      [save, read, close, launch, launch, read], session+[close, launch]):
            self.assertTrue(qa_batch._session_gap(case, steps))
        self.assertFalse(qa_batch._session_gap(case, session*2))
        for text in ("Start with no saved draft. Launch.", "Launch with no stored draft.",
                     "Start with a saved draft. Edit without reopening."):
            self.assertFalse(qa_batch._session_gap(dict(criterion=dict(expected=text)), [read]))
        rt = Mock(should_stop=lambda:False, operator_stop=lambda:False, initial_frame="preview")
        rt.invoke.side_effect = [dict(text="40,50"),dict(text="70,80")]
        qa_batch._bind_buttons(rt, [dict(steps=session, local_text_file="Example/draft.txt")])
        self.assertEqual(rt.button_bindings, {(40,50):"Store", (70,80):"Finish"})
        self.assertEqual([s["label"] for s in session if s["verb"]=="click"], ["point:40:50","point:70:80","point:1:1"])
    def test_missing_final_exit(self):
        from supervisor import qa_batch as qb
        read = dict(verb="expect", label="readout:editor:1", value="")
        click = dict(verb="click", label="Quit", value="")
        end = dict(verb="expect", label="launcher", value="Relaunch")
        launch = dict(click, label="point:1:1")
        steps = [read, click, end, launch, read]
        case = dict(case_id="x", criterion=dict(id="a", expected="Reopen and verify. Exit closes the window."),
                    behavior={})
        for text in ("Reopen and verify.", "Do not exit.", "Confirm no exit.", "Read Exit."):
            self.assertFalse(qb._missing_final_exit(dict(criterion=dict(expected=text)), steps))
        self.assertFalse(qb._missing_final_exit(case, steps+[click,end]))
        self.assertFalse(qb._missing_final_exit(case, [read]*23))
        self.assertFalse(qb._missing_final_exit(case, [click]*19+[read]))
        script = dict(coverage="complete",requires_interaction=True,reason="test",steps=steps)
        packet = dict(tools=dict(guest_ui=dict(profile_switch=True), profile_evidence="present"))
        with TemporaryDirectory() as d:
            rt = SimpleNamespace(cycle=Path(d),should_stop=lambda:False,operator_stop=lambda:False,invoke=Mock())
            (rt.cycle/"evidence").mkdir()
            for tail, accepted in [(steps+[click,end],True), (steps[:-1]+[click,end],False),
                    (steps+[launch,end],False), (steps+[click,read],False),
                    (steps[:-1]+[dict(read,value="5"),click,end],False)]:
                selected = [script]
                rt.invoke.return_value = dict(cases=[dict(case_id="x",program=dict(script,steps=tail))])
                qb._complete_transitions(rt, packet, [case], selected, "")
                self.assertTrue(rt.invoke.call_args.args[-1]["cases"][0]["append_exit"])
                self.assertEqual(selected[0]["steps"], tail if accepted else steps)
    def test_terminal_guest_exit(self):
        from supervisor import desktop_tools as dt, observation_evidence as ev, qa_batch
        ready = dict(verb="expect", label="readout:display:1", value="Ready")
        click = dict(verb="click", label="Finish", value="")
        final = dict(verb="expect", label="launcher", value="Relaunch")
        steps = [ready, click, final]
        program = dict(steps=steps, local_text_file="Example/draft.txt")
        qa_batch._preflight(program, dict(guest_ui=dict(profile_switch=True)))
        with self.assertRaises(ValueError):
            qa_batch._preflight(program, dict(guest_ui={}))
        for malformed in ([ready, final], [ready, click, final, ready], [ready, dict(click,label="point:1:1"), final],
                          [ready, click, dict(final,value="Desktop")]):
            with self.assertRaises(ValueError):
                dt.compile_steps(malformed)
        user = "a"*64
        client = dt.LauncherClient(None, dict(id="one"), {})
        client.discovery = dict(status="available", profile_switch=True, tools=["click"])
        client._exchange = Mock(side_effect=[user+" standard denied absent", "sent", user+" exited none absent"])
        capture = dt.ProfileCapture(program["local_text_file"], steps)
        capture.client = client
        token = dt.profile_capture.set(capture)
        try:
            capture.sample(0, "frame")
            self.assertEqual(client.call("click 20 25"), "sent")
        finally:
            dt.profile_capture.reset(token)
        self.assertEqual([s["token"] for s in capture.records],["standard","exited"])
        actions = [dt.visual_action(x) for x in steps]
        frames = [dict(passed=True, action_sha256=governance.digest(a), screenshot_sha256="frame") for a in actions]
        frames[1].update(input_backend="guest_launcher",tool_reply="sent")
        frames[2]["actual"] = "Relaunch Open as second user"
        req = dict(dynamic_desktop=program, profile_samples=capture.records)
        receipt = dict(assertion_request=req, actions=actions)
        def verify(samples, clicks):
            req["profile_samples"] = samples
            facts = ev.profile_observations(receipt, dict(lease="one"), clicks)
            return ev.session_boundaries(facts,actions,clicks)
        boundary, = verify(capture.records, frames)
        self.assertEqual(boundary["launcher"]["target"],"exit")
        for samples, readings in [(capture.records[:1],frames),
                ([capture.records[0],dict(capture.records[1],token="standard")],frames),
                (capture.records,frames[:2]+[dict(frames[2],actual="Desktop")]),
                (capture.records,[frames[0],dict(frames[1],tool_reply="refused"),frames[2]])]:
            with self.assertRaises(ValueError):
                verify(samples, readings)
    def test_exit_before_restart(self):
        from supervisor import desktop_tools as dt, observation_evidence as ev, qa_batch
        read = dict(verb="expect", label="readout:editor:1", value="4")
        click = dict(verb="click", label="Finish", value="")
        end = dict(verb="expect", label="launcher", value="Relaunch")
        launch = dict(click, label="point:1:1")
        steps = [read, click, end, launch, read, click, end]
        script = dict(steps=steps, local_text_file="Example/draft.txt")
        tools = dict(guest_ui=dict(profile_switch=True))
        qa_batch._preflight(script, tools)
        self.assertEqual(dt.launcher_readings(steps), {2,6})
        self.assertIsNone(dt.ProfileCapture(None, steps[:5]).exit_at)
        self.assertEqual(dt.ProfileCapture(None, steps).exit_at, 5)
        for bad in (steps[:3]+[read], steps[:4]+[click,end], [read, launch, end]):
            with self.assertRaises(ValueError):
                qa_batch._preflight(dict(script,steps=bad), tools)
        actions = [dt.visual_action(s) for s in steps]
        frames = [dict(passed=True, action_sha256=governance.digest(a), screenshot_sha256=str(i),
                       actual=steps[i]["value"], input_backend="guest_launcher", tool_reply="sent")
                  for i,a in enumerate(actions)]
        facts = [dict(action=i, screenshot=str(i) if i>=0 else None, user_sha256="a"*64,
                      lease="one", storage="absent", token="standard" if i>=0 else "exited",
                      account_sink="denied" if i>=0 else "none") for i in (0,-1,4,-1)]
        request = dict(dynamic_desktop=script, profile_samples=facts)
        receipt = dict(assertion_request=request, actions=actions)
        verified = ev.profile_observations(receipt, dict(lease="one"), frames)
        self.assertEqual([x["launcher"]["target"] for x in ev.session_boundaries(verified, actions, frames)],
                         ["same_user","exit"])
        for i, change in [(1,dict(tool_reply="refused")), (2,dict(actual="Other")),
                          (3,dict(action_sha256="changed")), (6,dict(passed=False))]:
            bad = list(frames)
            bad[i] = dict(frames[i],**change)
            with self.assertRaises(ValueError):
                ev.profile_observations(receipt, dict(lease="one"), bad)
    def test_coordinate_slot(self):
        from supervisor import qa_batch
        original = dict(verb="click",label="",value="point:110:160")
        steps = [original,dict(original, label="Other"),dict(original,value="unbound")]
        row = dict(case_id="step",program=dict(steps=steps))
        self.assertEqual(qa_batch._proposal([row],"step")["steps"],
                         [dict(original,label=original["value"],value="")]+steps[1:])
        self.assertIsNone(qa_batch._proposal([row,row],"step"))
    def test_account_preflight_counts_actions_once(self):
        from supervisor import acceptance_planning as ap
        row = dict(id="c", target_key="t", target=dict(platform="windows", capability="desktop"),
                   expected="As user A, then user B, reopen separately as A and B")
        with patch.object(cc, "required_criteria", return_value=[row]), patch.object(ap, "observer", return_value="ok"):
            def check():
                return ap.assess(None, {}, explicit=True)["c"]
            self.assertEqual(check(), dict(observer="ok", limits=dict(steps=24, inputs=19, switches=3)))
            # One initial read plus exit, launch and read per switch.
            for count, exceeds in [(7, False), (8, True)]:
                with patch.object(ap.ns, "account_switches", return_value=count):
                    self.assertEqual("gap" in check(), exceeds)

    def test_exit_requires_qualified_live_readout(self):
        from supervisor import qa_batch as qb, desktop_tools as dt
        read = dict(verb="expect", label="readout", value="Ready")
        click = dict(verb="click", label="Finish", value="")
        end = dict(verb="expect", label="launcher", value="Relaunch")
        steps = [read, click, end]
        self.assertEqual(dt.visual_action(read)["selector"], "screen:readout")
        with self.assertRaisesRegex(ValueError, "readout:ROLE:N"):
            dt.launcher_readings(steps)
        live = dict(read, label="readout:display:1")
        with self.assertRaisesRegex(ValueError, "changed readings"):
            dt.require_readout_change([live, click, end])
        corrected = [live, dict(click, label="Toggle"), dict(live, value="Active"), click, end]
        qb._preflight(dict(steps=corrected), dict(guest_ui=dict(profile_switch=True)))
        dt.require_readout_change(corrected)
        case = dict(criterion=dict(expected="Close the fresh window"), behavior=dict(direct_exit=True))
        self.assertFalse(qb._session_gap(case, [live, click, end]))
        for invalid in ([], [live], steps, corrected, [live, click], [live, dict(click, label="point:1:1"), end]):
            self.assertTrue(qb._session_gap(case, invalid))
            with self.assertRaises(ValueError):
                dt.require_direct_exit(invalid)

    def test_startup_profile_review(self):
        from supervisor import qa_batch as qb
        read = dict(verb="expect", label="readout:display:1", value="Ready")
        program = dict(steps=[read], coverage="complete", reason="Initial view",
                       requires_interaction=False, local_text_file=None)
        target = "Example/state.txt"
        measured = dict(program, local_text_file=target)
        tools = dict(profile_evidence="present", guest_ui=dict(profile_switch=True))
        cases = [dict(case_id=k, criterion=dict(id=k), behavior={}, combined_inspection=True)
                 for k in ("startup", "other")]
        rt = Mock(should_stop=lambda:False, operator_stop=lambda:False)
        for file, allowed in [(target, True), ("../state.txt", False), (None, False)]:
            plans = [program, measured]
            rt.invoke.return_value = dict(cases=[dict(case_id="startup", program=dict(program, local_text_file=file))])
            qb._retry_missing_labels(rt, dict(tools=tools), cases, plans, "")
            self.assertTrue(rt.invoke.called)
            review, = rt.invoke.call_args.args[3]["cases"]
            self.assertEqual(review["case_id"], "startup")
            self.assertIn("local_text_file", review["change_error"])
            self.assertEqual(plans, [measured if allowed else program, measured])
        changed = dict(measured, local_text_file="Other/state.txt")
        rt.invoke.return_value = dict(cases=[dict(case_id="startup", program=changed)])
        plans = [measured, measured]
        cases[0]["behavior"] = dict(literals=["Missing"])
        qb._retry_missing_labels(rt, dict(tools=tools), cases, plans, "")
        self.assertEqual(plans[0], measured)
        cases[0]["behavior"] = {}
        rt.reset_mock()
        qb._retry_missing_labels(rt, dict(tools=tools), cases, [program, program], "")
        rt.invoke.assert_not_called()

    def test_launcher_correction_keeps_session_and_assertions(self):
        from supervisor import desktop_tools as dt, final_qa, qa_batch as qb
        tools = dict(profile_evidence="present", controls={})
        guest = dict(status="available", diagnostics=["close"])
        final_qa._guest_controls(tools, guest)
        self.assertNotIn(dt.EXIT_CLICK, tools["controls"]["close"])
        final_qa._guest_controls(tools, dict(guest, profile_switch=True))
        self.assertIn(dt.EXIT_CLICK, tools["controls"]["close"])
        read = dict(verb="expect", label="readout:display:1", value="Ready")
        close = dict(verb="close", label="", value="")
        launch = dict(verb="click", label="point:1:1", value="")
        end = dict(verb="expect", label="launcher", value="Relaunch")
        original = dict(steps=[read, close, launch, read, close, end], coverage="complete",
                        reason="Restart then finish", requires_interaction=True, local_text_file=None)
        case = dict(case_id="x", criterion=dict(id="c", expected="Reopen then finish"), behavior={})
        with self.assertRaisesRegex(ValueError, "close.*click"):
            qb._preflight(original, tools)
        rt = Mock(should_stop=lambda:False, operator_stop=lambda:False)
        fixed = original["steps"][:-2] + [dict(launch, label="Finish"), end]
        for steps, allowed in [(fixed[1:], False), (fixed, True)]:
            selected = [original]
            rt.invoke.return_value = dict(cases=[dict(case_id="x", program=dict(original, steps=steps))])
            qb._retry_missing_labels(rt, dict(tools=tools), [case], selected, "")
            sent, = rt.invoke.call_args.args[3]["cases"]
            self.assertRegex(sent["change_error"], "close.*click")
            self.assertEqual(selected[0]["steps"], steps if allowed else original["steps"])

    def test_sessions(self):
        from supervisor import observation_evidence as ev, qa_batch, native_selection as ns
        expected="As user A, save. Switch to user B and save. Return to A and then reopen as B."
        self.assertEqual(ns.account_switches(expected),3)
        ordinal = ("With one user signed in, switch to a second fresh Windows user. "
                   "Return to the first user. Open as the second user.")
        self.assertEqual(ns.account_switches(ordinal),3)
        self.assertTrue(ns.needs_profiles("another fresh Windows account"))
        self.assertFalse(ns.needs_profiles("one user performs a second edit"))
        self.assertEqual(ns.account_switches("Open the first file and second file as one user."),0)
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

    def test_here_string_boundary(self):
        command = "@'\nconst text = '@rule';\n'@ | node -\nexit $LASTEXITCODE"
        self.assertTrue(sr._single_here_string(command))
        for bad in ("if ($false) {\n" + command, command + "\n'@ | node",
                    command.replace("\n'@ |", "\n  '@ |"), command.replace("\n'@ |", "\n@ |")):
            self.assertFalse(sr._single_here_string(bad))

    def test_static_context(self):
        from supervisor import functional_qa as qa
        from native_qa import contracts
        with TemporaryDirectory() as d:
            index = Path(d) / "index.html"
            index.write_text('<button id="go">Send</button><input id="x" type="checkbox">'
                             '<b id="dup">1</b><b id="dup">1</b><input id="private" type="password">')
            runtime = SimpleNamespace(agency=SimpleNamespace(safe_path=lambda root, name: root / name),
                                      stage=Path(d),files={"index.html": sr.file_ref(index)["sha256"]})
            hints = qa._static_controls(runtime)
            self.assertEqual(hints,[dict(tag="button",selector="#go",caption="Send"),
                                    dict(tag="input",selector="#x",type="checkbox")])
            runtime.files["index.html"] = "0"*64
            with self.assertRaises(ValueError):
                qa._static_controls(runtime)
        key = dict(criterion_id="A",target_key="t")
        packet = dict(test_scope=dict(static_browser_bound=True), markup_hints=hints,
                      approved_plans=[dict(key,literals=["Send","Done"])])
        start = dict(operation="navigate",path="index.html")
        enabled = dict(operation="assert",selector="enabled:#go",operator="equal",expected="true")
        click = dict(operation="click",selector="#go")
        visible = dict(enabled,selector="present:Done")
        scenario = dict(criterion_keys=[key],method="browser",actions=[start,enabled,click,visible])
        augmented = qa._static_reads(scenario, packet)
        a = augmented["actions"]
        self.assertEqual(a,[dict(start,path="/index.html"),dict(enabled,selector="#go",expected="Send"),
                            enabled,click,visible,dict(enabled,selector='text="Done"',expected="Done")])
        contracts.plan("web",a)
        self.assertEqual(qa._static_reads(augmented,packet),augmented)
        self.assertEqual(qa._static_reads(scenario,{}),scenario)
        self.assertEqual(len(qa._static_reads(dict(scenario,actions=[start,click]+[visible]*48),
                                              packet)["actions"]),50)
        for path in ("../other.html","//other/index.html","https://other/index.html","%2f%2fother.html"):
            raw = dict(scenario,actions=[dict(start,path=path),click])
            with self.assertRaises(ValueError):
                contracts.plan("web",qa._static_reads(raw,packet)["actions"])
        cfg = dict(native_qa=dict(builds=dict(web=dict(provider="static_web"))))
        binding = dict(department="qa",criterion_keys=[{}]*9)
        self.assertEqual(sr.department_budget(cfg,binding),1080)
        self.assertEqual(sr.department_budget(dict(cfg,department_budgets={"qa":120}),binding),120)

    def test_command_context(self):
        from supervisor import functional_qa as qa
        cli = dict(id="cli", target=dict(platform="any",capability="cli"), expected="Shared CLI format")
        component = dict(id="component", target=dict(platform="any",capability="component"),
                         expected="Verify dependencies")
        other = dict(id="other", target=dict(platform="web",capability="browser"), expected="Select")
        runtime = SimpleNamespace(contract=dict(requirements=[dict(acceptance=[cli,component,other])]))
        self.assertEqual(qa._command_context(runtime,[component]),
                         [dict(id="cli",expected="Shared CLI format")])
        self.assertEqual(qa._command_context(runtime,[cli,component]),[])
        self.assertEqual(qa._command_context(runtime,[other]),[])

    def test_state_timeline(self):
        from supervisor import observation_evidence as evidence, functional_qa as qa
        with TemporaryDirectory() as d:
            file = Path(d)/"browser.json"
            events = [dict(sequence=1,scope="local")]
            common = dict(request_counts=dict(local=1,external=0),request_events=events,
                          routing="same-origin only, other routes aborted, service workers blocked")
            actions = [dict(operation="navigate",path="/"),dict(operation="click",selector="#send"),
                       dict(operation="state",selector="#info")]
            changed = [dict(selector="#info",before="Draft",after="Sent")]
            results = [dict(common,operation="navigate"), dict(common,operation="click",displayed_text=changed),
                       dict(common,operation="state",visible=True,output="Sent",output_complete=True)]
            request = dict(dynamic_browser=dict(actions=actions))
            def load():
                governance.atomic(file,dict(results=results))
                receipt = dict(native_refs=[sr.file_ref(file)],assertion_request=request)
                return dict(actions=actions,request=request,browser_request_counts=evidence.browser_requests(receipt))
            supplied = load()
            qa._pair_browser_readings(supplied)
            self.assertEqual([x["action"] for x in supplied["actions"]],actions)
            self.assertIs(request["dynamic_browser"]["actions"],actions)
            self.assertEqual(supplied["actions"][1]["measured"]["displayed_text"],changed)
            row = supplied["actions"][2]["measured"]
            self.assertTrue(row["visible"] and row["state_complete"])
            self.assertEqual(row["state_output"],"Sent")
            self.assertNotIn("actual",row)
            results[-1]["output"] = "x"*501
            old = load()
            self.assertFalse(old["browser_request_counts"]["after_each_action"][2]["state_complete"])
            old["browser_request_counts"]["after_each_action"].reverse()
            with self.assertRaisesRegex(ValueError,"order"):
                qa._pair_browser_readings(old)
            with self.assertRaisesRegex(ValueError,"order"):
                qa._pair_browser_readings(dict(load(),actions=actions[::-1]))
    def test_passive_browser_reads(self):
        from native_qa.browser_runner import text_geometry, control_state
        locator = Mock()
        locator.evaluate.side_effect = [True,"12px"]
        self.assertTrue(text_geometry(locator,{"width":800})["center_exposed"])
        self.assertEqual([call[0] for call in locator.method_calls],["bounding_box","evaluate","evaluate"])
        locate = lambda selector:locator
        action = dict(selector="visible:#info",operator="equal",expected="false")
        locator.is_visible.return_value = False
        for count in (0,2):
            locator.count.return_value = count
            with self.assertRaises(ValueError):
                control_state(action,locate)
        locator.count.return_value = 1
        hidden = control_state(action,locate)
        self.assertTrue(hidden["passed"])
        self.assertFalse(hidden["visible"] or hidden["center_exposed"])
        locator.evaluate.side_effect = [False,True,dict(tag="button",id="another")]
        focus = control_state(dict(action,selector="focused:#field",expected="true"),locate)
        self.assertFalse(focus["passed"])
        self.assertEqual(focus["active_element"]["id"],"another")
        locator.focus.assert_not_called()
        locator.click.assert_not_called()

    def test_viewport(self):
        from native_qa import contracts
        from supervisor import observation_evidence as evidence
        step = dict(operation="click",selector="viewport:390")
        self.assertEqual(evidence.viewport_width(contracts.action("web",step)),390)
        self.assertIsNone(evidence.viewport_width(dict(operation="click",selector="#send")))
        for width in ("-1","319","1921","True","375.5"):
            with self.assertRaises(ValueError):
                evidence.viewport_width(dict(step,selector="viewport:" + width))
        with TemporaryDirectory() as d:
            file = Path(d)/"report.json"
            result = dict(operation="click", passed=True, viewport_width=390, viewport=dict(width=390,height=720),
                          layout=dict(client=390,scroll=490), request_counts=dict(local=1,external=0),
                          request_events=[dict(sequence=1,scope="local")],
                          routing="same-origin only, other routes aborted, service workers blocked")
            governance.atomic(file, dict(results=[result]))
            receipt = dict(native_refs=[sr.file_ref(file)],
                           assertion_request=dict(dynamic_browser=dict(actions=[step])))
            row, = evidence.browser_requests(receipt)["after_each_action"]
            self.assertEqual(row["layout"],{"client":390,"scroll":490})
            step["selector"] = "viewport:800"
            with self.assertRaisesRegex(ValueError,"viewport"):
                evidence.browser_requests(receipt)
    def test_browser_choice_trace(self):
        from supervisor import observation_evidence as evidence, functional_qa as qa
        role = "role:checkbox:Blue"
        with TemporaryDirectory() as d:
            file = Path(d)/"browser.json"
            events = [dict(sequence=1,scope="local")]
            nav = dict(operation="navigate",request_counts=dict(local=1,external=0),request_events=events,
                       routing="same-origin only, other routes aborted, service workers blocked",
                       checked_choices={role:False})
            def read(state):
                governance.atomic(file,dict(results=[nav,dict(nav,operation="click",checked_choices={role:state})]))
                receipt = dict(native_refs=[sr.file_ref(file)],assertion_request=dict(dynamic_browser=dict(actions=[{},{}])))
                return evidence.browser_requests(receipt)["after_each_action"]
            self.assertEqual([a["checked_choices"][role] for a in read(True)],[False,True])
            nav["enabled_buttons"] = {"role:button:Apply":False}
            self.assertIs(read(True)[1]["enabled_buttons"]["role:button:Apply"],False)
            for bad in ({role:True}, {"role:button:":True}, {"role:button:Apply":"false"}):
                nav["enabled_buttons"] = bad
                with self.assertRaisesRegex(ValueError,"button"):
                    read(True)
            del nav["enabled_buttons"]
            with self.assertRaisesRegex(ValueError,"choice"):
                read("false")
        key = dict(criterion_id="A",target_key="k")
        action = dict(operation="click",selector=role)
        scenario = dict(method="browser",criterion_keys=[key],actions=[dict(operation="navigate",path="/"),action])
        hints = [dict(selector="#a",text="Blue"),dict(selector="#b",text="Done"),
                 dict(selector="#c",text="Copy"),dict(selector="#d",text="Copy")]
        packet = dict(test_scope=dict(static_browser_bound=True),initial_locator_hints=[dict(initial_path="/",controls=hints)],
                      approved_plans=[dict(key,literals=["Blue","Done","Copy"],initially_absent=["Done"])])
        result = qa._static_reads(scenario,packet)["actions"]
        self.assertEqual(result,[scenario["actions"][0],dict(operation="assert",selector="#a",
                                                             operator="equal",expected="Blue"),action])
        self.assertEqual(len(qa._static_reads(dict(scenario,actions=[dict(operation="navigate",path="/other"),action]),
                                              packet)["actions"]),2)
    def test_pinned_tcl_prerequisite(self):
        pinned = Path("pinned")
        exe = pinned/"python.exe"
        dirs = [pinned/"tcl"/name for name in ("tcl8.6","tk8.6")]
        launch = f"@'\nimport demo as sample\n'@ | & '{exe}' -E -s -S -B -\nexit $LASTEXITCODE"
        prefix = f"$env:TCL_LIBRARY = '{dirs[0]}'\n$env:TK_LIBRARY = '{dirs[1]}'\n"
        def matches(command, blocked=True, description="retry"):
            return sr._pinned_python_import(command,{"demo.py":"manifest"},description,
                (exe,dirs),"","",named=True,tcl_block=blocked)
        inline = f"""& '{exe}' -E -s -S -B -c "import demo; import tkinter as tk; tk.Tk()" """
        for sep in (";", "\n", "\r\n"):
            self.assertTrue(matches(inline + sep + "  exit $LASTEXITCODE", description="demo.py"))
        for end in ("\nexit 0", "\nexit $LASTEXITCODE; echo ok", "\nother\nexit $LASTEXITCODE",
                    "exit $LASTEXITCODE", "\nexit $LASTEXITCODE_EXTRA"):
            self.assertFalse(matches(inline + end, description="demo.py"))
        self.assertTrue(matches(prefix+launch))
        self.assertFalse(matches(prefix+launch,False,"demo.py"))
        self.assertFalse(matches(prefix+launch,True,"other.py"))
        for invalid in (prefix.replace("8.6","9.9"),prefix+prefix,prefix.replace("TK_LIBRARY","OTHER"),
                        prefix+"Write-Output ignored\n"):
            self.assertFalse(matches(invalid+launch))
        for bad in ("import unrelated","# import demo","if False: import demo"):
            self.assertFalse(matches(prefix+launch.replace("import demo as sample",bad)))
    def test_static_discovery(self):
        from supervisor import functional_qa as qa
        from native_qa import contracts, integration
        with TemporaryDirectory() as d:
            root = Path(d)
            path = root/"diagnostic.json"
            text = dict(selector="#label",text="Label")
            governance.atomic(path,dict(results=[dict(passed=True,rendered_hints=[text,text,{}])]))
            recipe = dict(provider="static_web",deployment=dict(kind="static_web",runtime={}))
            native = dict(project="test",install_root=d,builds=dict(web=recipe),checks=[])
            rt = SimpleNamespace(config=dict(state_dir=d,native_qa=native),stage=root,files={},should_stop=lambda:False)
            candidate = dict(source_id="s",tree_id="t",candidate_id="c")
            assignment = dict(assignment_id="a",candidate=candidate,contract_sha256="h",candidate_manifest_sha256="m",
                              criteria=[dict(id="x",target=dict(platform="web",capability="browser"))])
            mgr = Mock()
            mgr.evidence_config.return_value = dict(runtime="sealed")
            mgr.describe.return_value = dict(candidate=candidate,execution="native",platform="web",purpose="diagnostic",
                environment=contracts.digest(mgr.evidence_config.return_value),cleanup=dict(status="passed"),
                status="passed",artifact=str(path))
            def measure(*args, **kwargs):
                self.assertEqual(kwargs["purpose"],"diagnostic")
                self.assertEqual([a["operation"] for a in kwargs["diagnostic"][1]],["navigate","assert"])
                return [dict(id=kwargs["only"],status="passed",evidence="demo")]
            with patch.object(integration,"check_capability"), patch.object(integration,"manager",return_value=mgr), \
                    patch.object(integration,"run_review",side_effect=measure) as run:
                qa._discover_static(assignment,rt)
                qa._discover_static(assignment,rt)
                run.assert_called_once()
                self.assertEqual(qa._interface_hints(rt,assignment)[0]["controls"],[text])
                other = dict(assignment,candidate_manifest_sha256="other")
                mgr.current.return_value = False
                with self.assertRaisesRegex(ValueError,"binding"):
                    qa._discover_static(other,rt)
                self.assertEqual(qa._interface_hints(rt,other),[])
                mgr.current.return_value = True
                mgr.describe.return_value["cleanup"]["status"] = "failed"
                with self.assertRaisesRegex(ValueError,"cleanup"):
                    qa._discover_static(dict(assignment,contract_sha256="changed"),rt)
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
            names = ["role:checkbox:One (5)", "role:checkbox:One (5)", "role:button:Other"]
            governance.atomic(path,dict(results=[dict(passed=True,choice_hints=names)]))
            qa._remember_interface(rt,assignment,[dict(operation="navigate",path="/")],sr.file_ref(path))
            same, = qa._interface_hints(rt,assignment)
            self.assertEqual(same["controls"][-1],dict(selector=names[0],text=None))
            self.assertEqual(len(same["controls"]),2)
            self.assertFalse(qa._interface_hints(rt,dict(assignment,contract_sha256="other")))

    def test_related_presence_control(self):
        from supervisor import functional_qa as qa
        plan = dict(literals=[], requires_change=False, independent_trace=False)
        blank = dict(operation="assert", selector="present:Sent", operator="equal", expected="false")
        click = dict(operation="click", selector="#confirm")
        show = dict(operation="assert", selector="#status", operator="equal", expected="Sent")
        scenario = dict(method="browser",actions=[click,blank],criterion_keys=[dict(criterion_id="a",target_key="k")])
        for tail in ([], [dict(blank,expected="true")], [click,show]):
            with self.assertRaisesRegex(ValueError,"positive state"):
                qa._behavior_selection(plan,dict(scenario,actions=[click,blank]+tail),False,related_outputs=["Sent"])
        qa._behavior_selection(plan,scenario,False,related_outputs=["Other"])
        updated = qa._visibility_control(dict(scenario,actions=[click,blank,click,show]))
        qa._behavior_selection(plan,updated,False,related_outputs=["Sent"])
    def test_initial_absence_with_positive_control(self):
        from supervisor import functional_qa as qa, acceptance_planning as ap
        row = dict(expected="Open the page. All items start off and Done is absent.",
                   target=dict(capability="browser"))
        self.assertEqual(ap.initial_absences(row, ["Done", "One"]), ["Done"])
        row["expected"] = "Open the page, then click and Done is absent."
        self.assertEqual(ap.initial_absences(row, ["Done"]), [])
        plan = dict(literals=["Done"], initially_absent=["Done"], independent_trace=False, requires_change=True)
        empty = dict(operation="assert", selector="present:Done", operator="equal", expected="false")
        show = dict(operation="click", selector="#show")
        positive = dict(empty, selector="#output", expected="Done")
        scenario = dict(method="browser", actions=[empty,show,positive],
                        criterion_keys=[dict(criterion_id="x",target_key="t")])
        ready = qa._visibility_control(scenario)
        self.assertEqual(ready["actions"], [empty,show,dict(empty,expected="true"),positive])
        self.assertEqual(qa._visibility_control(ready), ready)
        qa._behavior_selection(plan, ready, False)
        resize = dict(operation="click",selector="viewport:375")
        for actions in ([empty,show], [empty,positive], [positive,show,empty], [empty,resize,positive]):
            with self.assertRaises(ValueError):
                qa._behavior_selection(plan,qa._visibility_control(dict(scenario, actions=actions)),False)
        full = dict(scenario, actions=[empty]*48+[show,positive])
        self.assertIs(qa._visibility_control(full),full)

    def test_selection_tool_scope(self):
        from supervisor import functional_qa as qa
        runtime = SimpleNamespace(config={})
        local = qa._selection_prompt(runtime,["cli"],{})
        web = qa._selection_prompt(runtime,["browser"],dict(provider="static_web"))
        self.assertIn("stderr",local)
        self.assertNotIn("static_browser_bound",local)
        self.assertIn("static_browser_bound",web)
        self.assertNotIn("dynamic_web_bound",web)
        self.assertNotIn("stdout",web)
        self.assertIn("dynamic_web_bound",qa._selection_prompt(runtime,["api"],{}))
        with patch.object(qa.department_prompts,"for_call",return_value="owner text"):
            self.assertEqual(qa._selection_prompt(runtime,["browser"],{}),"owner text")

    def test_literal_diagnostic_retains_boundary(self):
        from supervisor import intake_assurance as ia
        row = dict(id="C",expected="No output",target_key="any",sprint_id=None,checkpoint="final")
        entries = [dict(kind="request",description="Print Done")]
        result = dict(criteria=[dict(criterion_id="C",literals=["Done"])],findings=[])
        with patch.object(cc,"required_criteria",return_value=[row]):
            with self.assertRaisesRegex(ia.InvalidReview, 'this criterion.*Done'):
                ia.behavior_plan({}, "x", result, entries)
            row["expected"] = "Displays Done"
            row["expected"] = "Displays Done and the computed value 42"
            result["criteria"][0]["literals"].append("42")
            plan = ia.behavior_plan({}, "x", result, entries)
            self.assertEqual(plan["criteria"][0]["literals"], ["Done"])
            self.assertEqual(plan["criteria"][0]["required_observations"][0]["description"], row["expected"])
            self.assertEqual(result["criteria"][0]["literals"], ["Done", "42"])

    def test_multiline_label(self):
        from supervisor import functional_qa as qa
        key = dict(criterion_id="A",target_key="k")
        plan = dict(key, literals=["Music"], requires_change=False, independent_trace=False)
        hint = dict(selector="css=#p > label:nth-of-type(1)", text="Music\n2 files")
        page = dict(initial_path="/",controls=[hint])
        packet = dict(test_scope=dict(static_browser_bound=True),approved_plans=[plan],initial_locator_hints=[page])
        scenario = dict(method="browser",criterion_keys=[key],actions=[dict(operation="navigate",path="/")])
        result = qa._static_reads(scenario,packet)
        self.assertEqual(qa._static_reads(result,packet),result)
        qa._behavior_selection(plan,result,False)
        check = result["actions"][1]
        self.assertEqual(check["expected"],hint["text"])
        for wrong in [dict(operator="contains"),dict(expected="Musical\n2 files"),
                      dict(selector=check["selector"]+" | //*"),dict(selector=hint["selector"])]:
            with self.assertRaises(ValueError):
                qa._behavior_selection(plan,dict(result,actions=[dict(check,**wrong)]),False)
        page["controls"].append(dict(hint,selector="css=#p > label:nth-of-type(2)"))
        self.assertEqual(qa._static_reads(scenario,packet),scenario)
    def test_withheld_click(self):
        from supervisor import functional_qa as qa
        action = dict(operation="click",selector="#play")
        capture = dict(locator=dict(count=1,matches=[dict(enabled=False)]))
        report = dict(status="inconclusive",observation=dict(diagnostics=dict(last_action=action,runtime=capture)))
        for marker in (None,"#pause","#play"):
            capture["withheld_disabled_click"] = marker
            reason = qa._native_reason(report,"")
            self.assertEqual(reason.startswith("inconclusive at "), marker=="#play")
        action["operation"] = "type"
        self.assertIn("Unconfirmed",qa._native_reason(report,""))
        action["operation"] = "click"
        report["status"] = "failed"
        self.assertIn("Unconfirmed",qa._native_reason(report,""))
    def test_css_label_pseudoclass_is_not_an_accessible_name(self):
        from supervisor.native_qa import browser_runner as browser
        page = Mock()
        page.get_by_label.return_value.count.return_value = 0
        selector = "label:nth-of-type(2) span:last-child"
        self.assertIs(browser.resolve_live(page,selector),page.locator.return_value)
        page.locator.assert_called_once_with(selector)
        self.assertIs(browser.resolve_live(page,"label:Option"),page.get_by_label.return_value)
        page.get_by_label.return_value.count.return_value = 1
        with self.assertRaisesRegex(ValueError,"Ambiguous"):
            browser.resolve_live(page,selector)
