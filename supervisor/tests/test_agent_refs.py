"""Short references never replace host checks or confer approval."""
from pathlib import Path
import json
import tempfile
import unittest
from unittest.mock import Mock, patch

from supervisor import agent_refs, project_contract as cc, project_intake as intake
from supervisor.tests.test_continuation_core import contract
from supervisor.tests.test_onboarding_review import agent_review


class ReferenceTests(unittest.TestCase):
    def test_scoped_identity_and_literal(self):
        digest = "a" * 64
        header = dict(assignment_id="b" * 32, operation_id="c" * 32,
                      contract_sha256=digest, target_key=digest, expected=digest)
        refs = agent_refs.References()
        wire = refs.encode(header)
        self.assertEqual(wire["expected"], digest)
        self.assertEqual(wire["target_key"], wire["contract_sha256"])
        self.assertEqual(refs.decode(wire), header)
        for key in ("assignment_id", "operation_id", "contract_sha256", "target_key"):
            self.assertLess(len(wire[key]), 16)
            self.assertEqual(refs.schema({"enum": [header[key]]}, key)["enum"], [wire[key]])
            with self.assertRaises(ValueError):
                agent_refs.References().decode({key: wire[key]})
            with self.assertRaises(ValueError):
                refs.decode({key: header[key]})
        for invalid in (wire["operation_id"], digest[:61], "unknown"):
            with self.assertRaises(ValueError):
                refs.decode({"target_key": invalid})

    def test_qa_measurements_and_check_catalogue(self):
        refs = agent_refs.References()
        check = "protected:" + "f" * 64
        measurement = "c" * 64
        projected = refs.encode(dict(approved_checks=[dict(id=check)], measurement_id=measurement))
        for key, full, short in (("approved_check_id", check, projected["approved_checks"][0]["id"]),
                                 ("measurement_id", measurement, projected["measurement_id"])):
            self.assertLess(len(short), 16)
            self.assertEqual(refs.schema({"enum": [full]}, key)["enum"], [short])
            self.assertEqual(refs.decode({key: short}), {key: full})
            with self.assertRaises(ValueError):
                refs.decode({key: full})

    def test_assisted_qa_uses_readonly_recovery_role(self):
        from supervisor.sprint_runtime import Runtime
        import engines, engine_settings, runner
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            agency = Mock()
            agency.snapshot.return_value = {"files": {}}
            agency.child_environment.return_value = {}
            agency.register_observed.return_value = False
            cfg = {"state_dir": tmp, "contract": {"path": str(folder / "contract.json")}}
            binding = dict(project_id="a"*32, assignment_id="b"*32, operation_id="c"*32,
                           department="qa", purpose="final", sprint_id=None, baseline={"identity_file": "baseline"})
            scope = cc.validate_contract(contract())
            runtime = Runtime(agency, cfg, folder, folder, {}, scope, binding, lambda: False)
            from supervisor import assisted_qa
            def run(argv, **kwargs):
                response = dict(diagnosis="Restore the missing terminal assertion",
                                steps=[dict(verb="expect", label="", value="Loaded")])
                intake.governance.atomic(folder / "qa-1.response.json", response)
                intake.governance.atomic(kwargs["process_record"], {"state": "released"})
                kwargs["stdout_path"].write_bytes(b"")
                return 0
            with (patch.object(engines, "build_command", return_value=[]) as build,
                  patch.object(engines, "parse_result", return_value={"terminal": True}),
                  patch.object(engine_settings, "resolve", return_value={"engine":"codex","model":"chosen"}) as resolve,
                  patch.object(engine_settings, "profile_environment", return_value={}),
                  patch.object(runner, "run_owned", side_effect=run)):
                steps = assisted_qa.repair(binding, runtime, dict(id="A1",target_key="windows"),
                                           {}, [], "End with an observable expectation")
            self.assertEqual(steps[0]["value"], "Loaded")
            self.assertEqual(resolve.call_args.args[1], "recovery")
            self.assertEqual(build.call_args.args[1], "recovery")
            self.assertFalse(build.call_args.kwargs["writable"])
            self.assertEqual(runtime.repair_model, "chosen")
            self.assertEqual(runtime.binding["department"], "qa")

    def test_runtime_qa_restores_exact_receipt_for_replay(self):
        from supervisor.sprint_runtime import Runtime
        import engines, engine_settings, runner
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            agency = Mock()
            agency.snapshot.return_value = {"files": {}}
            agency.child_environment.return_value = {}
            agency.register_observed.return_value = False
            cfg = {"state_dir": tmp, "contract": {"path": str(folder / "contract.json")}}
            binding = dict(project_id="a"*32, assignment_id="b"*32, operation_id="c"*32,
                           department="qa", purpose="final", sprint_id=None, baseline={"identity_file": "baseline"})
            scope = cc.validate_contract(contract())
            runtime = Runtime(agency, cfg, folder, folder, {}, scope, binding, lambda: False)
            measurement = "d"*64
            def run(argv, **kwargs):
                prompt = kwargs["stdin_path"].read_text(encoding="utf-8")
                schema = cc.read_json(folder / "qa-1.schema.json")
                self.assertNotIn(measurement, prompt + json.dumps(schema))
                wire = json.loads(prompt.split("ASSIGNMENT:\n")[1])
                short = wire["measurements"][0]["measurement_id"]
                response = {"judgments": [dict(measurement_id=short, obligations=[])]}
                cc._validate(response, schema)
                intake.governance.atomic(folder / "qa-1.response.json", response)
                intake.governance.atomic(kwargs["process_record"], {"state": "released"})
                kwargs["stdout_path"].write_bytes(b"")
                return 0
            with patch.object(engines, "build_command", return_value=[]), \
                 patch.object(engines, "parse_result", return_value={"terminal": True}), \
                 patch.object(engine_settings, "resolve", return_value={"engine":"codex","model":"test"}), \
                 patch.object(engine_settings, "profile_environment", return_value={}), \
                 patch.object(runner, "run_owned", side_effect=run):
                result = runtime.invoke("qa", "qa_behavior_review", "Review",
                    {**binding, "measurements": [{"measurement_id": measurement}]})
            self.assertEqual(result["judgments"][0]["measurement_id"], measurement)
            self.assertEqual(cc.read_json(folder / "qa-1.result.json"), result)

    def test_engineering_source_is_not_command_proof(self):
        from supervisor.sprint_runtime import Runtime, file_ref, engineering_python
        import agency
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp).resolve()
            stage = folder / "stage"
            stage.mkdir()
            source = stage / "test_session.py"
            source.write_text("pass", encoding="utf-8")
            binding = dict(department="engineering", assignment_id="a")
            api = Mock(safe_path=agency.safe_path)
            api.snapshot.return_value = {"files": {"test_session.py": file_ref(source)["sha256"]}}
            cfg = {"state_dir": tmp, "contract": {"path": str(folder / "contract.json")}}
            runtime = Runtime(api, cfg, folder, stage, {}, {"context": []}, binding, lambda: False)
            ref = dict(path=source.name, sha256=file_ref(source)["sha256"])
            self.assertFalse(runtime.verify_source(ref, binding))
            runtime.measured_sources = {source.name: ref["sha256"]}
            self.assertTrue(runtime.verify_source(ref, binding))
            self.assertFalse(runtime.verify_source(ref, dict(assignment_id="b")))
            self.assertFalse(runtime.verify_evidence(ref))
            source.write_text("changed", encoding="utf-8")
            self.assertFalse(runtime.verify_source(ref, binding))
            self.assertIsNone(engineering_python(cfg, "qa"))
            self.assertIsNone(engineering_python(dict(execution_worker={"runtime": "pinned"}), "engineering"))

    def test_discovery_requires_matching_stage_and_exit(self):
        from supervisor.sprint_runtime import Runtime, file_ref
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp).resolve()
            (folder / "evidence").mkdir()
            api = Mock()
            api.snapshot.return_value = {"files": {"app/tests/test_session.py": "d"*64}}
            binding = dict(department="engineering", assignment_id="a")
            runtime = Runtime(api, {}, folder, folder, {}, {}, binding, lambda: False)
            event = dict(type="item.completed", item=dict(id="item_9", type="command_execution",
                command="& 'C:/Python315/python.exe' -E -s -S -B -m unittest discover -s app/tests -v; exit $LASTEXITCODE",
                exit_code=0))
            events = folder / "events.jsonl"
            events.write_text(json.dumps(event), encoding="utf-8")
            intake.governance.atomic(folder / "engineering-1.invocation.json",
                dict(assignment_id="a", events=file_ref(events)))
            check = dict(description="Ran component suite", result="passed")
            self.assertTrue(runtime.measure_engineering_check(check, binding))
            with self.assertRaises(ValueError):
                runtime.measure_engineering_check(dict(check, result="failed"), binding)
            with self.assertRaises(ValueError):
                runtime.measure_engineering_check(dict(check, description="python.exe -m unrelated"), binding)
            full = dict(check, description="python.exe -B -m unittest discover -s app/tests -v exited 0")
            self.assertTrue(runtime.measure_engineering_check(full, binding))
            api.snapshot.return_value = {"files": {"app.js": "d"*64}}
            pinned = folder / "Pinned Runtime" / "python.exe"
            with patch("supervisor.sprint_runtime.engineering_python", return_value=(pinned, [])), \
                    patch("shutil.which", return_value=None):
                for exe in (pinned, folder / "Other" / "python.exe"):
                    command = "@'\nprint('app.js')\n'@ | & '" + str(exe).replace("\\", "\\\\") + "' -E -s -S -B -\nexit $LASTEXITCODE"
                    event["item"]["command"] = command
                    events.write_text(json.dumps(event), encoding="utf-8")
                    intake.governance.atomic(folder / "engineering-1.invocation.json",
                        dict(assignment_id="a", events=file_ref(events)))
                    if exe == pinned:
                        self.assertTrue(runtime.measure_engineering_check(check, binding))
                    else:
                        with self.assertRaises(ValueError):
                            runtime.measure_engineering_check(check, binding)
            node = folder / "Test Runtime" / "node.exe"
            with patch("shutil.which", side_effect=lambda name: str(node) if name == "node" else None):
                for exe, flags, allowed in ((node, "-", True), (node, "--input-type=module -", True),
                                            (node, "- other", False), (node, "- -", False),
                                            (folder / "Other" / "node.exe", "-", False)):
                    event["item"]["command"] = ("@'\nrequire('./app.js')\n'@ | & '" + str(exe)
                                                + "' " + flags + "\nexit $LASTEXITCODE")
                    events.write_text(json.dumps(event), encoding="utf-8")
                    intake.governance.atomic(folder / "engineering-1.invocation.json",
                        dict(assignment_id="a", events=file_ref(events)))
                    if allowed:
                        self.assertTrue(runtime.measure_engineering_check(check, binding))
                    else:
                        with self.assertRaises(ValueError):
                            runtime.measure_engineering_check(check, binding)
            for suffix in ("node --input-type=commonjs; exit $LASTEXITCODE", "& node; exit $LASTEXITCODE",
                           "& python.exe -E -s -S -B -; exit $LASTEXITCODE",
                           "python -c noop; exit $LASTEXITCODE", "node; exit 0"):
                event["item"]["command"] = "@'\nrequire('./app.js')\n'@ | " + suffix
                events.write_text(json.dumps(event), encoding="utf-8")
                intake.governance.atomic(folder / "engineering-1.invocation.json",
                    dict(assignment_id="a", events=file_ref(events)))
                if suffix.endswith("0") or "-c noop" in suffix:
                    with self.assertRaises(ValueError):
                        runtime.measure_engineering_check(check, binding)
                else:
                    self.assertTrue(runtime.measure_engineering_check(check, binding))
            api.snapshot.return_value = {"files": {"voice.ps1": "d"*64}}
            parser = dict(check, description="PowerShell parser verified voice.ps1")
            with self.assertRaises(ValueError):
                runtime.measure_engineering_check(parser, binding)
            event["item"]["command"] = "[System.Management.Automation.Language.Parser]::ParseFile('voice.ps1', $t, $e)"
            events.write_text(json.dumps(event), encoding="utf-8")
            intake.governance.atomic(folder / "engineering-1.invocation.json",
                dict(assignment_id="a", events=file_ref(events)))
            self.assertTrue(runtime.measure_engineering_check(parser, binding))
            api.snapshot.return_value = {"files": {"different/test_session.py": "d"*64}}
            with self.assertRaises(ValueError):
                runtime.measure_engineering_check(check, binding)

    def test_candidate_recipe_requires_current_bytes(self):
        from supervisor.completion import verified_recipe
        from supervisor.sprint_runtime import file_ref
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            path = root / "README.md"
            path.write_text("Run the demo", encoding="utf-8")
            ref = dict(path=path.name, sha256=file_ref(path)["sha256"])
            files = {path.name: ref["sha256"]}
            self.assertTrue(verified_recipe(ref, root, files))
            self.assertFalse(verified_recipe(ref, root, {}))
            path.write_text("changed", encoding="utf-8")
            self.assertFalse(verified_recipe(ref, root, files))

    def test_partial_handoff_preserves_status_and_requires_real_inputs(self):
        from supervisor.engineering import complete_handoff
        ref = dict(path="source.py", sha256="a"*64)
        partial = dict(status="in_progress", candidate={"workspace_ref": ref},
                       continuation=dict(next_action="Finish the handler"),
                       outcomes=[dict(status="partial", evidence_refs=[ref])])
        for edit in (dict(continuation={}), dict(outcomes=[]), dict(candidate=None), dict(status="candidate_ready")):
            incomplete = dict(partial, **edit)
            complete_handoff(incomplete)
            self.assertNotIn("next_step", incomplete)
        complete_handoff(partial)
        self.assertEqual(partial["next_step"], dict(description="Finish the handler", progress_evidence_refs=[ref]))
        self.assertEqual(partial["status"], "in_progress")
        self.assertEqual(partial["outcomes"][0]["status"], "partial")

    def test_restore_sorted_handoff_references(self):
        refs = agent_refs.References()
        original = dict(workspace=dict(sha256="a"*64), handoff=dict(sha256="b"*64))
        wire = refs.encode(original)
        sorted_record = json.loads(json.dumps(original, sort_keys=True))
        replay = agent_refs.References()
        replay.prefix = refs.prefix
        replay.restore_assignment(sorted_record, wire)
        self.assertEqual(replay.decode(wire), original)
        with self.assertRaises(ValueError):
            replay.restore_assignment(sorted_record, dict(wire, handoff=wire["workspace"]))

    def test_candidate_measurement(self):
        refs = agent_refs.References(candidate_hash=lambda path: {"out.exe": "a" * 64}[path])
        record = dict(path="out.exe", sha256=None)
        self.assertEqual(refs.decode(record)["sha256"], "a" * 64)
        with self.assertRaises(KeyError):
            refs.decode(dict(path="unknown", sha256=None))

    def test_wildcards_never_expand_writable_authority(self):
        from supervisor.sprint_runtime import exact_writes
        self.assertEqual(exact_writes(["index.html","*.js","src/?.css"]),["index.html"])
        with self.assertRaises(ValueError):
            exact_writes(["*.js"])
        draft = contract()
        draft["authority"]["editable_paths"] = ["index.html","*.js"]
        with self.assertRaisesRegex(ValueError,"Wildcard"):
            intake._check_targets(cc.validate_contract(draft),{})

    def test_desktop_browser_requires_web_observer(self):
        draft = contract()
        draft.update(schema_version=2, requirements=cc.requirements(draft))
        draft.pop("roadmap")
        draft["project"]["qa_policy"] = "verification_required"
        target = dict(platform="web", capability="native")
        draft["requirements"][0]["acceptance"][0]["target"] = target
        with self.assertRaisesRegex(ValueError, "Web targets require browser"):
            intake._check_targets(cc.validate_contract(draft), {})
        target["capability"] = "browser"
        intake._check_targets(cc.validate_contract(draft), {})

    def test_global_prerequisite_repair_preserves_scope(self):
        draft = contract()
        draft.update(schema_version=2, requirements=cc.requirements(draft))
        draft.pop("roadmap")
        draft["project"]["qa_policy"] = "verification_required"
        draft = cc.validate_contract(draft)
        history = dict(previous_contract=draft, findings=[dict(id="A",criterion_id="CA",
            reason="Missing prerequisite",action="Record browser",status="defect")])
        schema = cc.read_json(Path(intake.__file__).parent / "schemas/project_contract_v2.json")
        first = draft["requirements"][0]
        outcome = dict(outcome=first["outcome"], expected={"E1":first["acceptance"][0]["expected"]},
                       additional_criteria=[])
        gate = dict(reason="Local browser",owner="qa",applies_to=[])
        with tempfile.TemporaryDirectory() as folder, patch.object(intake.adoption,"codex_request",
             return_value=dict(outcomes=dict(O1=outcome), responses=dict(D1="Added browser"),
                               additional_prerequisites=[gate])):
            result = cc.validate_contract(intake._repair(folder, schema, dict(payload={}, read_scope={}), history))
        self.assertEqual(result["prerequisites"],[gate])
        self.assertEqual(draft["prerequisites"],[])
        self.assertEqual(result["authority"],draft["authority"])
        self.assertEqual(result["requirements"],draft["requirements"])

    def test_retry_exact_draft_through_transport(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "control"
            draft = contract()
            draft["roadmap"][0]["outcomes"][0]["acceptance"][0].update(
                target={"platform": "windows", "capability": "native"})
            draft.update(schema_version=2, requirements=cc.requirements(draft))
            draft.pop("roadmap")
            with patch.object(intake.adoption, "codex_request", side_effect=[draft, {"scope_digest": "bad"}]):
                with self.assertRaises(ValueError):
                    intake.submit(root, dict(project_name="Demo", objective="Demo", independent_qa=True, location=str(Path(tmp)/"work")))
            folder = intake.intake_dir(root)
            rejection = (folder / "assurance-rejection-1.json").read_bytes()
            digest = json.loads(rejection)["contract_sha256"]
            before = cc.read_json(folder / "intake.json")
            with self.assertRaises(ValueError):
                intake.retry_review(root, folder.name, "0"*64)

            def reviewer(cfg, role, work, output, prompt, **kwargs):
                context = cc.read_json(work / "context.json")
                schema = cc.read_json(kwargs["schema_path"])
                self.assertNotIn(digest, json.dumps([context, schema]))
                self.assertNotIn("target_key", schema["properties"]["findings"]["items"]["properties"])
                scope = cc.read_json(folder / "assurance-drafts" / digest / "contract.json")
                result = agent_review(scope, context["source_ids"], [dict(id="D1", criterion_id="CA",
                    status="deferred", invariant="Observe startup", reason="Needs desktop", action="Launch")])
                self.assertNotIn("scope_digest",schema["properties"])
                self.assertNotIn("id",schema["properties"]["findings"]["items"]["properties"])
                cc._validate(result, schema)
                result["findings"][0]["criterion_id"] = "missing"
                with self.assertRaises(ValueError):
                    cc._validate(result, schema)
                result["findings"][0]["criterion_id"] = "CA"
                intake.governance.atomic(output, result)
                return {}

            with patch.object(intake.adoption.engines, "planning_request", side_effect=reviewer) as model:
                status = intake.retry_review(root, folder.name, digest)
                self.assertEqual(model.call_count, 1)
            self.assertEqual(status["phase"], "review")
            self.assertFalse(status["approval_path"])
            self.assertEqual(before["conversation"], cc.read_json(folder / "intake.json")["conversation"])
            self.assertEqual((folder / "assurance-rejection-1.json").read_bytes(), rejection)
            saved = cc.read_json(next(folder.glob("assurance-reviews/*.json")))
            self.assertEqual(saved["scope_digest"], digest)
            self.assertEqual(len(saved["findings"][0]["target_key"]), 64)
            with self.assertRaises(ValueError):
                intake.retry_review(root, folder.name, digest)
