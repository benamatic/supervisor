import copy
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "tools"), str(ROOT / "supervisor")]
import adoption
import adapter
import approved_plan
import onboard


def fixture_plan(evidence):
    # A deterministic planning double for the supplied reading-list fixture.
    assert "remove a title" in evidence["excerpts"]["README.md"]
    requirements = [
        {"id": "READ-001", "version": "1", "text": "Add unique titles and list in insertion order."},
        {"id": "READ-002", "version": "1", "text": "Remove a title and return whether it existed."}]
    tasks = []
    checks = {}
    for i, req in enumerate(requirements):
        rid = req["id"]
        tasks.append({"id": "TASK-" + str(i), "summary": req["text"], "scope": ["reading_list.py"],
                      "evidence": ["README.md"], "criteria": [req["text"]], "requirement_ids": [rid],
                      "queue": "integration", "verification_only": i == 0,
                      "dependencies": [] if i == 0 else ["TASK-0"]})
        code = ("from reading_list import ReadingList; b=ReadingList(); "
                + ("b.add('A'); b.add('A'); print(b.titles())" if i == 0 else
                   "b.add('A'); print(b.remove('A'), b.remove('A'))"))
        expected = "['A']" if i == 0 else "True False"
        checks[rid] = {"test": "ReadingTest::test_result", "python":
            "import unittest\nfrom supervisor_blackbox import check\n"
            "class ReadingTest(unittest.TestCase):\n"
            "    def test_result(self):\n"
            f"        r = check({['python.exe', '-B', '-c', code]!r})\n"
            "        self.assertEqual(r.exit_code, 0)\n"
            f"        self.assertEqual(r.output.strip(), {expected!r})\n"}
    return {"brief": "Offline reading list", "design": "Python library", "roadmap": "Verify then remove",
            "requirements": requirements, "tasks": tasks, "checks": checks,
            "adoption": {"finish": "Both requirements independently pass", "assumptions": [],
                "blockers": [], "conflicts": [], "requirements": {
                    r["id"]: {"kind": "confirmed", "refs": ["README.md"], "reason": "Stated in README",
                              "disposition": "baseline" if i == 0 else "missing"}
                    for i, r in enumerate(requirements)}}}


def structured_fixture(prompt, context, schema=None, **kwargs):
    if schema is None or "Independently review" in prompt:
        return {"accepted": True, "scope_ok": True, "assertions_ok": True, "blockers": [],
                "requirements": {"READ-001": "Matches README", "READ-002": "Matches README"}}
    requirements = [] if context["fixed"] else [
        {"id": "READ-001", "text": "Add unique titles and list in insertion order.", "refs": ["README.md"]},
        {"id": "READ-002", "text": "Remove a title and return whether it existed.", "refs": ["README.md"]}]
    sprints = [{"id": f"SPRINT-{i}", "summary": "Verify the reading list milestone",
                "requirement_ids": [row["id"]], "dependencies": [], "scope": ["reading_list.py"]}
               for i, row in enumerate(context["fixed"] or requirements, start=1)]
    return {"requirements": requirements, "sprints": sprints, "questions": [], "assumptions": [],
            "engineering_blockers": [], "acceptance_blockers": [], "live_acceptance": []}


class AdoptionTest(unittest.TestCase):
    @unittest.skipUnless(sys.platform == "win32", "Production preparation requires a Windows worker runtime")
    @unittest.skip("Historical v0.3.x compiled-plan route; run with its pinned release")
    def test_discovered_commands_prepare_without_manual_configuration(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            source = root / "product"
            (source / "test").mkdir(parents=True)
            (source / "pyproject.toml").write_text('[project]\nname="sample"\n')
            (source / "test/test_app.py").write_text("import unittest\n")
            runtime = root / "runtime"
            runtime.mkdir()
            (runtime / "python.exe").write_bytes(b"pinned test runtime")
            work = root / "control"
            args = SimpleNamespace(mode="adopt", source=source, objective="Complete sample",
                delegate=True, continue_onboarding=False, runtime=runtime, commands_file=None,
                clarification=None, cycles=None, prepare_only=True, plan_only=False)
            response = {"requirements": [{"id": "R", "text": "Observable behavior", "refs": ["client-request"]}],
                "sprints": [{"id": "S", "summary": "Implement", "scope": ["."], "dependencies": [],
                             "requirement_ids": ["R"], "engineering_criterion": ""}],
                "questions": [], "assumptions": [], "engineering_blockers": [], "acceptance_blockers": [],
                "live_acceptance": [], "project_commands": {"test_commands": [], "validation_commands": []}}
            real_prepare = onboard.prepare
            with patch.object(onboard, "native_root", return_value=None), \
                    patch.object(adoption, "codex_request", return_value=response) as model, \
                    patch.object(onboard, "prepare", side_effect=lambda *a, **kw: real_prepare(*a, codex=sys.executable, **kw)):
                adoption.run(onboard, work, args)
            profile = work / "agency/profile/project.json"
            config = adoption.load(profile)
            self.assertEqual(config["test_commands"], [["python.exe", "-B", "-m", "unittest", "discover", "-s", "test", "-v"]])
            self.assertEqual(adoption.load(work / "agency/onboarding.json")["stage"], "prepared")
            self.assertEqual(model.call_count, 1)
            inspected = subprocess.run([sys.executable, "-B", str(ROOT / "supervisor/agency.py"),
                                        "--config", str(profile), "inspect"], capture_output=True, text=True)
            self.assertEqual(inspected.returncode, 0, inspected.stderr)
            self.assertEqual(json.loads(inspected.stdout)["ready_count"], 1)

    @unittest.skip("Historical v0.3.x compiled-plan route; run with its pinned release")
    def test_adopt_current_project_with_nested_supervisor_checkout(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            source = root / "existing-project"
            shutil.copytree(ROOT / "supervisor/tests/fixtures/reading-list", source)
            subprocess.run(["git", "init", "-q", str(source)], check=True)
            subprocess.run(["git", "-C", str(source), "add", "."], check=True)
            checkout = source / "supervisor"
            (checkout / "examples/onboarding").mkdir(parents=True)
            shutil.copyfile(ROOT / "supervisor/tests/fixtures/legacy-plan.json", checkout / "examples/onboarding/plan.json")
            subprocess.run(["git", "init", "-q", str(checkout)], check=True)
            args = SimpleNamespace(workspace=source, doctor=False, mode="adopt", source=None,
                objective="Finish the existing reading list", delegate=True, continue_onboarding=False,
                runtime=None, commands_file=None, clarification=None, cycles=None, plan_only=True)
            with patch.object(onboard, "project_control", return_value=root / "external-control"), \
                    patch.object(onboard, "ROOT", checkout):
                work = onboard.select_workspace(args)
                self.assertEqual(args.source, source)
                self.assertFalse(work.is_relative_to(source))
                def model(prompt, context, schema=None, **kwargs):
                    if "Independently review" in prompt:
                        return {"accepted": True, "scope_ok": True, "assertions_ok": True,
                                "requirements": {"READ-001": "Matches README", "READ-002": "Matches README"}}
                    self.assertEqual(context["evidence"]["source_excludes"], ["supervisor"])
                    self.assertFalse(any(name.startswith("supervisor/") for name in context["evidence"]["files"]))
                    return structured_fixture(prompt, context, schema)
                with patch.object(adoption, "codex_request", side_effect=model):
                    adoption.run(onboard, work, args)
            state = adoption.load(work / "agency/onboarding.json")
            self.assertEqual(state["source_excludes"], ["supervisor"])
            self.assertEqual(state["stage"], "approved")
            self.assertFalse((source / "agency").exists())
            config = {"mode": "project", "source_root": str(source), "source_excludes": state["source_excludes"]}
            base = adapter.snapshot(config)
            (checkout / "tool-update.txt").write_text("new supervisor version", encoding="utf-8")
            self.assertEqual(adapter.snapshot(config)["source_id"], base["source_id"])
            self.assertEqual(base["source_id"], state["source_id"])
            self.assertIn("reading_list.py", base["files"])

    @unittest.skip("Historical v0.3.x compiled-plan route; run with its pinned release")
    def test_fixture_agent_verifies_baseline_and_promotes_missing_behavior(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            source = root / "source"
            shutil.copytree(ROOT / "supervisor/tests/fixtures/reading-list", source)
            work = root / "control"
            args = SimpleNamespace(mode="adopt", source=source, objective="Finish this reading list",
                delegate=True, continue_onboarding=False, runtime=None, commands_file=None,
                clarification=None, cycles=None, plan_only=True)
            def model(prompt, context, schema=None, **kwargs):
                if "Independently review" in prompt:
                    return {"accepted": True, "scope_ok": True, "assertions_ok": True,
                            "requirements": {"READ-001": "Matches README", "READ-002": "Matches README"}}
                return structured_fixture(prompt, context, schema)
            with patch.object(adoption, "propose", side_effect=lambda state, evidence, *args: fixture_plan(evidence)), \
                    patch.object(adoption, "codex_request", side_effect=model):
                adoption.run(onboard, work, args)
            compiled = work / "agency/compiled"
            # Fixture-only local check adapter. Production uses the Windows AppContainer.
            check = root / "check.py"
            check.write_text(
                "import os, sys\nfrom pathlib import Path\nfrom types import SimpleNamespace\nimport subprocess\n"
                f"sys.path.insert(0, {str(ROOT / 'supervisor')!r})\n"
                "import protected_blackbox\n"
                "def execute(argv, identity):\n"
                " r = subprocess.run([sys.executable, *argv[1:]], capture_output=True, text=True)\n"
                " return SimpleNamespace(output=r.stdout, exit_code=r.returncode)\n"
                "ids = ['test_requirement_0.py::ReadingTest::test_result']\n"
                "if os.environ['AGENCY_TASK_ID'] == 'TASK-1': ids.append('test_requirement_1.py::ReadingTest::test_result')\n"
                f"result = protected_blackbox.run_suite(Path({str(compiled / 'suite')!r}), ids, execute, restricted=True)\n"
                "raise SystemExit(0 if result.passed else 1)\n", encoding="utf-8")
            cfg = {"mode": "fixture", "workflow": "routed", "enabled": True, "source_root": str(source),
                   "state_dir": str(root / "state"), "ownership_lock_root": str(root / "locks"),
                   "tasks_file": str(compiled / "tasks.json"),
                   "codex": [sys.executable, "-B", str(ROOT / "supervisor/tests/fake_codex.py")],
                   "validation_commands": [[sys.executable, "-B", "-c", "pass"]],
                   "test_commands": [[sys.executable, "-B", str(check)]]}
            profile = root / "profile.json"
            profile.write_text(json.dumps(cfg), encoding="utf-8")
            result = subprocess.run([sys.executable, "-B", str(ROOT / "supervisor/agency.py"),
                "--config", str(profile), "run", "--cycles", "2"], capture_output=True, text=True, timeout=60)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            state = adoption.load(root / "state/state.json")
            self.assertEqual([d["task_id"] for d in state["decisions"]], ["TASK-0", "TASK-1"],
                             result.stdout + result.stderr)
            self.assertIn("def remove", (source / "reading_list.py").read_text(encoding="utf-8"))

    def test_inventory_preserves_dirty_git_and_rejects_sensitive_layout(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            source = root / "source"
            shutil.copytree(ROOT / "supervisor/tests/fixtures/reading-list", source)
            subprocess.run(["git", "init", "-q", str(source)], check=True)
            subprocess.run(["git", "-C", str(source), "add", "."], check=True)
            (source / "reading_list.py").write_text("# uncommitted\n", encoding="utf-8")
            before = subprocess.check_output(["git", "-C", str(source), "status", "--porcelain"])
            evidence = adoption.inventory(source)
            self.assertIn("README.md", evidence["excerpts"])
            self.assertEqual(before, subprocess.check_output(["git", "-C", str(source), "status", "--porcelain"]))
            (source / ".env.example").write_text("API_KEY=example-value", encoding="utf-8")
            with_template = adoption.inventory(source)
            self.assertIn(".env.example", with_template["files"])
            self.assertNotIn(".env.example", with_template["excerpts"])
            self.assertNotEqual(evidence["source_id"], with_template["source_id"])
            with self.assertRaises(ValueError):
                adoption.layout(source / "control", source, ROOT)
            (source / ".env").write_text("secret", encoding="utf-8")
            with self.assertRaises(ValueError):
                adoption.inventory(source)

    @unittest.skip("Historical v0.3.x compiled-plan route; run with its pinned release")
    def test_adoption_requires_full_explicit_acceptance_matrix_through_approval(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            work = root / "control"
            source = work / "product"
            runtime = root / "runtime"
            runtime.mkdir()
            (runtime / "python.exe").write_bytes(b"fixture runtime")
            subprocess.run([sys.executable, "-B", str(ROOT / "tools/onboard.py"), "--workspace", str(work),
                            "--runtime", str(runtime)], check=True, capture_output=True)
            self.assertFalse((work / "agency/onboarding.json").exists())
            self.assertEqual(adoption.load(work / "agency/runtime.json")["root"], str(runtime))
            self.assertIn(str(ROOT).replace("\\", "/"), (work / "agency/KICKOFF.md").read_text(encoding="utf-8"))
            shutil.copytree(ROOT / "supervisor/tests/fixtures/reading-list", source, dirs_exist_ok=True)
            spec = root / "milestone.md"
            spec.write_text("Complete both reading-list journeys.", encoding="utf-8")
            matrix = source / "acceptance.json"
            matrix.write_text(json.dumps({"requirements": [{"id": "READ-001"}, {"id": "READ-002"}]}),
                              encoding="utf-8")
            args = SimpleNamespace(mode="adopt", source=source, objective="Finish this reading list",
                delegate=False, continue_onboarding=False, runtime=None, commands_file=None,
                clarification=None, cycles=None, spec=spec, acceptance_matrix=matrix)

            def model(prompt, context, schema=None, **kwargs):
                evidence = context["evidence"]
                self.assertEqual(evidence["required_ids"], ["READ-001", "READ-002"])
                self.assertEqual(evidence["excerpts"]["client-spec"], spec.read_text(encoding="utf-8"))
                return structured_fixture(prompt, context, schema)

            with patch.object(adoption, "codex_request", side_effect=model):
                adoption.run(onboard, work, args)
            path = work / "agency/plan.json"
            original = path.read_bytes()
            plan = adoption.load(path)
            # A narrow but otherwise valid plan must not pass manual approval.
            del plan["requirements"][1]
            del plan["tasks"][1]
            del plan["checks"]["READ-002"]
            del plan["adoption"]["requirements"]["READ-002"]
            approved_plan.render(plan, "valid-but-incomplete")
            adoption.save(path, plan)
            with self.assertRaisesRegex(ValueError, "missing acceptance cases: READ-002"):
                onboard.compile_plan(work, adoption.digest(path.read_bytes()), None)
            self.assertFalse((work / "agency/compiled").exists())
            path.write_bytes(original)
            spec.write_text("Changed scope", encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "intake document changed"):
                onboard.compile_plan(work, adoption.digest(original), None)
            spec.write_text("Complete both reading-list journeys.", encoding="utf-8")
            onboard.compile_plan(work, adoption.digest(original), None)
            self.assertEqual(len(adoption.load(work / "agency/compiled/tasks.json")), 2)

    @unittest.skip("Historical v0.3.x compiled-plan route; run with its pinned release")
    def test_interrupted_assertion_revision_can_resume(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            source = root / "source"
            shutil.copytree(ROOT / "supervisor/tests/fixtures/reading-list", source)
            work = root / "control"
            args = SimpleNamespace(mode="adopt", source=source, objective="Finish this reading list",
                delegate=True, continue_onboarding=False, runtime=None, commands_file=None,
                clarification=None, cycles=None, plan_only=True)
            evidence = adoption.inventory(source)
            plan = fixture_plan(evidence)
            bad_checks = copy.deepcopy(plan["checks"])
            bad_checks["READ-001"]["python"] = bad_checks["READ-001"]["python"].replace(
                "self.assertEqual(r.exit_code, 0)", "self.assertEqual(int(r.output.strip()), 0)")
            rejected = {"accepted": False, "scope_ok": True, "assertions_ok": False,
                        "blockers": ["Strengthen assertions"]}
            accepted = {"accepted": True, "scope_ok": True, "assertions_ok": True, "blockers": [],
                        "requirements": {"READ-001": "Verified", "READ-002": "Verified"}}

            with patch.object(adoption, "propose", return_value=plan), patch.object(
                    adoption, "codex_request", side_effect=[rejected, {"checks": bad_checks}, {"checks": bad_checks}]):
                with self.assertRaisesRegex(ValueError, "literal value"):
                    adoption.run(onboard, work, args)
            self.assertTrue((work / "agency/review-revision.json").exists())
            self.assertFalse((work / "agency/compiled").exists())
            args.mode, args.continue_onboarding = None, True
            with patch.object(adoption, "codex_request", side_effect=[{"checks": plan["checks"]}, accepted]) as calls:
                adoption.run(onboard, work, args)
            self.assertEqual(calls.call_count, 2)
            self.assertEqual(adoption.load(work / "agency/onboarding.json")["stage"], "approved")

    @unittest.skipUnless(os.name == "nt", "The trusted assertion host requires Windows")
    @unittest.skip("Historical v0.3.x compiled-plan route; run with its pinned release")
    def test_delegated_adoption_uses_bootstrap_runtime_for_continuous_launch(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            work = root / "control"
            source = root / "external-product"
            shutil.copytree(ROOT / "supervisor/tests/fixtures/reading-list", source)
            runtime = root / "runtime"
            runtime.mkdir()
            (runtime / "python.exe").write_bytes(b"fixture runtime")
            onboard.init(work, runtime=runtime)
            args = SimpleNamespace(mode="adopt", source=source, objective="Finish this reading list",
                delegate=True, continue_onboarding=False, runtime=None, commands_file=None,
                clarification=None, cycles=None, native_static_root=None, plan_only=True)
            plan = fixture_plan(adoption.inventory(source))
            accepted = {"accepted": True, "scope_ok": True, "assertions_ok": True, "blockers": [],
                        "requirements": {"READ-001": "Verified", "READ-002": "Verified"}}
            with patch.object(adoption, "propose", return_value=plan), patch.object(
                    adoption, "codex_request", return_value=accepted):
                adoption.run(onboard, work, args)
            self.assertEqual(adoption.load(work / "agency/onboarding.json")["stage"], "approved")
            args.mode, args.continue_onboarding, args.plan_only = None, True, False
            agency = work / "agency"
            compiled = agency / "compiled"
            approval = agency / "delegation-approval.json"
            profile = agency / "profile/project.json"
            profile.parent.mkdir()
            cfg = {"source_root": str(source), "tasks_file": str(compiled / "tasks.json"),
                   "requirements_file": str(compiled / "requirements.json"),
                   "protected_suite": {"root": str(compiled / "suite"),
                                       "checks": adoption.load(compiled / "checks.json")},
                   "approved_plan": {"sha256": adoption.load(compiled / "approval.json")["plan_sha256"],
                       "path": str(agency / "plan.json"), "compiled": str(compiled),
                       "delegation": {"path": str(approval), "sha256": adoption.digest(approval.read_bytes())}}}
            with patch.object(onboard, "prepare", side_effect=lambda *a, **kw: adoption.save(profile, cfg)) as prepare, \
                    patch.object(adoption.subprocess, "run", return_value=SimpleNamespace(returncode=0)) as launch:
                adoption.run(onboard, work, args)
            self.assertEqual(prepare.call_args.args[1], runtime)
            self.assertEqual(prepare.call_args.kwargs["source"], source)
            self.assertEqual([call.args[0][-1] for call in launch.call_args_list], ["serve", "release-check"])
            self.assertEqual(adoption.load(work / "agency/onboarding.json")["stage"], "completed")

    @unittest.skip("Historical v0.3.x compiled-plan route; run with its pinned release")
    def test_delegated_plan_provenance_and_resume(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            source = root / "source"
            shutil.copytree(ROOT / "supervisor/tests/fixtures/reading-list", source)
            work = root / "control"
            args = SimpleNamespace(mode="adopt", source=source, objective="Finish this reading list",
                delegate=True, continue_onboarding=False, runtime=None, commands_file=None,
                clarification=None, cycles=None)
            def model(prompt, context, schema=None, **kwargs):
                if "Independently review" in prompt:
                    return {"accepted": True, "scope_ok": True, "assertions_ok": True, "blockers": [],
                            "requirements": {"READ-001": "Matches README", "READ-002": "Matches README"}}
                return structured_fixture(prompt, context, schema)
            with patch.object(adoption, "codex_request", side_effect=model) as calls, \
                    patch.object(adoption, "discover_runtime", return_value=None):
                adoption.run(onboard, work, args)
                import onboarding_stages
                before = onboarding_stages.project(work / "agency")
                self.assertEqual([row["status"] for row in before["stages"]], ["approved", "blocked", "pending"])
                self.assertEqual(set(before["graph"]),
                                 {task["id"] for task in adoption.load(work / "agency/plan.json")["tasks"]})
                args.mode, args.continue_onboarding = None, True
                adoption.run(onboard, work, args)
                after = onboarding_stages.project(work / "agency")
                self.assertEqual(before["contract_identity"], after["contract_identity"])
                self.assertEqual(before["history"], after["history"])
                resource_id = after["resource_plan"]["identity"]
                resource_plan = adoption.load(work / "agency/resource-plans" / (resource_id + ".json"))
                resource_plan["identity"] = resource_id
                onboarding_stages.verify_resource_plan(work / "agency", resource_plan)
                selected_commands = work / "agency/commands.json"
                original_commands = selected_commands.read_bytes()
                selected_commands.write_bytes(original_commands + b" ")
                with self.assertRaisesRegex(ValueError, "Reviewed preparation input changed"):
                    onboarding_stages.verify_resource_plan(work / "agency", resource_plan)
                selected_commands.write_bytes(original_commands)
                self.assertEqual(calls.call_count, 1)
            state = adoption.load(work / "agency/onboarding.json")
            self.assertEqual((state["mode"], state["stage"]), ("adopt", "approved"))
            plan = adoption.load(work / "agency/plan.json")
            evidence = adoption.inventory(source)
            bad = copy.deepcopy(plan)
            bad["adoption"]["requirements"]["READ-001"]["refs"] = ["invented.md"]
            with self.assertRaises(ValueError):
                adoption.validate_provenance(bad, evidence)
            bad = copy.deepcopy(plan)
            bad["tasks"][0]["requirement_ids"] = []
            with self.assertRaises(ValueError):
                adoption.validate_provenance(bad, evidence)
            record = adoption.load(work / "agency/delegation-approval.json")
            self.assertEqual(record["plan_sha256"], hashlib.sha256((work / "agency/plan.json").read_bytes()).hexdigest())
            approval_path = work / "agency/delegation-approval.json"
            binding = {"sha256": record["plan_sha256"], "delegation": {
                "path": str(approval_path), "sha256": hashlib.sha256(approval_path.read_bytes()).hexdigest()}}
            approval_path.write_text("{}", encoding="utf-8")
            self.assertIsNone(onboarding_stages.project(work / "agency")["contract_identity"])
            with self.assertRaisesRegex(ValueError, "record changed"):
                approved_plan.verify_profile({"approved_plan": binding})
            approved_plan.verify(work / "agency/plan.json", record["plan_sha256"], work / "agency/compiled")
            (source / "reading_list.py").write_text("# changed", encoding="utf-8")
            with self.assertRaises(ValueError):
                adoption.run(onboard, work, args)

    @unittest.skip("Historical v0.3.x compiled-plan route; run with its pinned release")
    def test_review_rejection_and_guided_compatibility(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            source = root / "source"
            shutil.copytree(ROOT / "supervisor/tests/fixtures/reading-list", source)
            evidence = adoption.inventory(source)
            plan = fixture_plan(evidence)
            with patch.object(adoption, "codex_request", return_value={"accepted": False, "blockers": ["unclear"]}):
                with self.assertRaises(ValueError):
                    adoption.review({"mode": "adopt", "source": str(source), "objective": "Finish"},
                                    evidence, plan, "hash")
            args = SimpleNamespace(mode="guided", source=None, objective="A tally", delegate=False, runtime=None,
                                   continue_onboarding=False, cycles=None)
            adoption.run(onboard, root / "guided", args)
            self.assertEqual(adoption.load(root / "guided/agency/discovery.json")["idea"], "A tally")
            self.assertEqual(adoption.load(root / "guided/agency/onboarding.json")["mode"], "guided")


if __name__ == "__main__":
    unittest.main()
