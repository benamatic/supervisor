"""Focused regressions for command provenance and Windows local QA."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from supervisor import functional_qa as qa, governance, project_contract as cc, qa_python
from supervisor.sprint_runtime import Runtime, bind_qa_request_schema, file_ref


class CommandEvidenceTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        (self.root / "evidence").mkdir()

    def test_import_requires_real_pinned_command(self):
        api = Mock()
        api.snapshot.return_value = {"files": {"sample.py": "d" * 64}}
        binding = dict(department="engineering", assignment_id="a")
        runtime = Runtime(api, {}, self.root, self.root, {}, {}, binding, lambda: False)
        exe = Path(r"C:\Pinned Runtime\python.exe")
        events = self.root / "events.jsonl"
        check = dict(description="Checked sample.py via Python stdin", result="passed")
        command = (r'"C:\\Tools\\pwsh.exe" -Command "@' + "'\nimport sample as s\n"
                   + r'print(\"ok\")' + "\n'@ | & '" + str(exe).replace("\\", "\\\\")
                   + "' -E -s -S -B -; exit \"'$LASTEXITCODE'")
        def measure(line, code=0, output=""):
            event = dict(type="item.completed", item=dict(id="item_8", type="command_execution",
                                                         command=line, exit_code=code, aggregated_output=output))
            events.write_text(json.dumps(event), encoding="utf8")
            governance.atomic(self.root / "engineering-1.invocation.json",
                              dict(assignment_id="a", events=file_ref(events)))
            return runtime.measure_engineering_check(check, binding)
        with patch("supervisor.sprint_runtime.engineering_python", return_value=(exe, [])):
            ref = measure(command)
            self.assertEqual(cc.read_json(ref["path"])["observed_commands"][0]["command"], command)
            for bad in ("# import sample", "import unrelated", "if False: import sample", "'import sample'"):
                with self.assertRaises(ValueError):
                    measure(command.replace("import sample as s", bad))
            for bad in (command.replace("Pinned", "Other"), command.replace("$LASTEXITCODE", "0")):
                with self.assertRaises(ValueError):
                    measure(bad)
            with self.assertRaises(ValueError):
                measure(command, 1)
            check["description"] = "Executed the staged sample module."
            self.assertTrue(measure(command))
            with self.assertRaises(ValueError):
                measure(command.replace("import sample", "import other"))
            check["description"] = "Pinned runtime. Output: Import OK; Version 2.; Entry: True. Exit code 0."
            inline = (r'"C:\\Tools\\pwsh.exe" -Command "& ' + "'" + str(exe).replace("\\", "\\\\")
                      + r"""' -E -s -S -B -c \"import sample; print('Import OK; Version 2. Entry: True')\"; exit "'$LASTEXITCODE'""")
            for cmd in (inline, command):
                output = "Import OK; Version 2.\r\nEntry: True\n"
                self.assertTrue(measure(cmd, output=output))
                with self.assertRaises(ValueError):
                    measure(cmd, output=output.replace("True", "False"))
                for bad in ("import unrelated", "if False: import sample", "# import sample"):
                    with self.assertRaises(ValueError):
                        measure(cmd.replace("import sample", bad), output=output)
                with self.assertRaises(ValueError):
                    measure(cmd, 1, output)

    def test_component_selection(self):
        row = dict(id="C", target_key="k", target=dict(platform="any", capability="component"))
        spec = cc.read_json(Path(qa.__file__).parent / "schemas/qa_observation_request.json")
        scoped = bind_qa_request_schema(spec, dict(criteria=[row]), {})
        self.assertEqual(scoped["properties"]["observations"]["items"]["properties"]["method"]["enum"],
                         ["component"])
        self.assertFalse(qa._allowed_local(row, "local_command"))
        self.assertFalse(qa._allowed_local(dict(target=dict(platform="windows", capability="native")), "component"))

    def test_local_planning_preserves_obligation_and_error(self):
        row = dict(id="A", target_key="k", target=dict(platform="any", capability="cli"))
        plan = dict(criterion_id="A", required_observations=[dict(id="check")])
        assignment = dict(schema_version=1, project_id="p", assignment_id="a", operation_id="op",
                          contract_sha256="c"*64, sprint_id=None, candidate_manifest_sha256="d"*64,
                          criteria=[row])
        packet = dict(assignment)
        prompt = qa._include_plan_context({"A": plan}, packet, [row], "")
        self.assertNotIn("Use browser", prompt)
        self.assertIn("contrasting input", prompt)
        spec = cc.read_json(Path(qa.__file__).parent / "schemas/qa_observation_request.json")
        schema = bind_qa_request_schema(spec, packet, {})["properties"]["observations"]["items"]
        self.assertIn("oracle_observation_ids", schema["required"])
        self.assertEqual(schema["properties"]["oracle_observation_ids"]["items"]["enum"], ["check"])
        request = dict(qa._header(assignment), observations=[])
        runtime = SimpleNamespace(should_stop=lambda: False, invoke=Mock(return_value=request))
        errors = [{"error": "unrelated"}]
        with patch.object(qa, "_validate_selection", side_effect=ValueError("missing exit")):
            self.assertIsNone(qa._retry_individual_plans(assignment, runtime, prompt, packet, errors=errors))
        self.assertEqual(runtime.invoke.call_count, 2)
        self.assertIn("missing exit", runtime.invoke.call_args.args[2])
        self.assertIn("missing exit", qa._selection_error(errors, ("A", "k")))
        self.assertIn("unrelated", qa._selection_error(errors, ("B", "k")))

    def test_disposable_component_streams(self):
        stage = self.root / "stage"
        stage.mkdir()
        script = stage / "echo.py"
        script.write_text("import sys\nprint(sys.argv[1])\nif sys.argv[1]=='b': print('warning',file=sys.stderr)\n")
        runtime = SimpleNamespace(config=dict(profile_version=2, state_dir=str(self.root)),
            cycle=self.root, stage=stage, files={script.name: file_ref(script)["sha256"]},
            contract=dict(authority=dict(local_execution=True), project=dict(qa_policy="verification_required")),
            should_stop=lambda: False, verify_evidence=lambda ref: Path(ref["path"]).is_relative_to(self.root))
        if not qa_python.available(runtime):
            self.skipTest("requires Windows base x64 CPython")
        self.addCleanup(qa_python.release, runtime)
        row = dict(id="C", target_key="k", target=dict(platform="any", capability="component"),
                   expected="Check dependency behavior and output")
        keys = [dict(criterion_id="C", target_key="k")]
        assignment = dict(schema_version=1, assignment_id="a", project_id="p", operation_id="op",
                          contract_sha256="c"*64, sprint_id=None, candidate_manifest_sha256="d"*64,
                          candidate=dict(manifest_sha256="d"*64), criteria=[row])
        scenario = dict(id="s", method="component", criterion_keys=keys, timeout_seconds=60,
                        fixture_refs=[], steps=[], assertions=[])
        for i, arg in enumerate("aba"):
            scenario["steps"].append(dict(id=str(i), argv=["python", "echo.py", arg], cwd="."))
            for source, value in (("stdout", arg+"\n"), ("exit_code", 0), ("stderr", "")):
                scenario["assertions"].append(dict(id=source+str(i), criterion_keys=keys,
                    step_id=str(i), source=source, operator="equals", expected=value))
        qa._validate_selection(dict(qa._header(assignment), observations=[scenario]), assignment, runtime, {})
        qa._behavior_selection(dict(literals=["a"], requires_change=True, independent_trace=False), scenario, False)
        # A valid independent expectation for both streams must survive replay.
        warning = next(a for a in scenario["assertions"] if a["id"] == "stderr1")
        warning["expected"] = "warning\n"
        result, = qa._measure_scenario(assignment, scenario, runtime, {}, [row])
        good, = result["observations"][0]["evidence_refs"]
        self.assertEqual(qa.evidence.verify_receipt(good, runtime)["status"], "passed")

        warning["expected"] = ""
        scenario["method"] = "local_command"
        row["target"]["capability"] = "cli"
        result, = qa._measure_scenario(assignment, scenario, runtime, {}, [row])
        ref, = result["observations"][0]["evidence_refs"]
        receipt = qa.evidence.verify_receipt(ref, runtime)
        self.assertEqual(receipt["status"], "failed")
        readings = receipt["assertion_request"]["measurements"]
        self.assertEqual(readings["stderr0"]["actual"], "")
        self.assertEqual(readings["stderr1"]["actual"], "warning\n")
        self.assertEqual(readings["stdout1"]["actual"], "b\n")
        self.assertFalse(readings["stderr1"]["passed"])
        self.assertEqual(qa._worker_context(receipt)["appcontainer_capability_counts"], [0, 0, 0])
        qa.evidence._verify_command_logs(receipt, transition=True)
        receipt["actions"][1]["stderr_ref"] = receipt["actions"][0]["stderr_ref"]
        with self.assertRaisesRegex(ValueError, "Unbound command streams"):
            qa.evidence._verify_measurement(receipt, runtime)
        Path(receipt["actions"][0]["stderr_ref"]["path"]).write_bytes(b"changed")
        with self.assertRaisesRegex(ValueError, "Invalid observation evidence"):
            qa.evidence.verify_receipt(ref, runtime)
