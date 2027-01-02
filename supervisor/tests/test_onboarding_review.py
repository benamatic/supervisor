"""Disposable intake and receipt replay. No model, installation or provider access."""
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from supervisor import completion, functional_qa as qa, governance, intake_assurance as ia
from supervisor import observation_evidence as evidence, project_contract as cc, project_intake as intake
from supervisor.tests.test_continuation_core import contract


def intake_draft():
    draft = contract()
    draft["schema_version"] = 2
    draft["requirements"] = [o for s in draft.pop("roadmap") for o in s["outcomes"]]
    return draft


def finding(row, status, reason, action, key=None):
    return dict(id=key or row["id"], criterion_id=row["id"], target_key=row["target_key"],
                invariant=row["expected"], status=status, reason=reason, action=action)


def review(scope, sources, findings):
    rows = cc.required_criteria(scope)
    return dict(scope_digest=ia.scope_digest(scope), findings=findings,
                coverage=[dict(source_ref_or_request_excerpt=k, outcome_ids=[r["outcome_id"] for r in rows],
                               criterion_ids=[r["id"] for r in rows], justification="Required journeys",
                               disposition="covered") for k in sources],
                criteria=[dict(criterion_id=r["id"], requires_change=r["id"] in ("A8", "CA"),
                               independent_trace=r["id"] in ("A7", "A8"),
                               literals=["EXACT"] if "EXACT" in r["expected"] else []) for r in rows])


def agent_review(scope, sources, findings):
    value = review(scope, sources, findings)
    targets = {r["id"]: r["target"] for r in cc.required_criteria(scope)}
    for row in value["criteria"]:
        target = targets[row["criterion_id"]]
        literals = row.pop("literals")
        if qa.web_capability(target) in ("browser", "native"):
            row["ui_text"] = [dict(text=text, requires_verbatim_text=True) for text in literals]
            if target["platform"] == "windows" and target.get("capability") == "native":
                row["transition"] = "control_change" if row.pop("requires_change") else "observe"
        else:
            row["exact_output_text"] = literals
    return dict(findings=[{k:v for k,v in f.items() if k not in ("id","target_key")} for f in findings],
                coverage={f"S{i}":dict(criterion_ids=r["criterion_ids"], justification=r["justification"])
                          for i,r in enumerate(value["coverage"],1)},
                criteria={r["criterion_id"]:{k:v for k,v in r.items() if k!="criterion_id"}
                          for r in value["criteria"]})


class ReviewTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.control = self.root / "control"
        self.control.mkdir()
        ref = self.root / "ideas.txt"
        ref.write_text("Voice, background and private modes, offline plans and history.")
        self.data = dict(independent_qa=True, location=str(self.root / "product"), references=[str(ref)],
                         project_name="Assistant", objective="Build a fresh assistant from these ideas. Reliability first.")

    def test_starting_state_comes_from_source_not_request_handles(self):
        literal = "Rabcdef01-7"
        self.data["objective"] = "Display " + literal
        draft = intake_draft()
        draft["project"].update(current_state="Original request, reference R1234abcd-1.",
                                delivery=dict(form="Local source", targets=["main.py"]))
        draft["requirements"][0]["acceptance"][0]["expected"] = "Display " + literal

        def model(prompt, data, schema=None, **kwargs):
            if "focus" in data:
                return dict(schema_version=1, source_id=data["source_id"], focus=data["focus"],
                            findings=[], commands=[], unknowns=[], prerequisites=[])
            if "contract" not in data:
                self.assertNotIn("current_state", schema["properties"]["project"]["properties"])
                return deepcopy(draft)
            proposal = data["contract"]
            self.assertEqual(proposal["project"]["current_state"], expected)
            self.assertEqual(proposal["project"]["delivery"], draft["project"]["delivery"])
            self.assertEqual(proposal["requirements"][0]["acceptance"][0]["expected"], "Display " + literal)
            self.assertEqual(any(c["kind"] == "discovery" for c in proposal["context"]), existing)
            return agent_review(proposal, data["source_ids"], [])

        with patch.object(intake.adoption, "codex_request", side_effect=model):
            for existing in (False, True):
                expected = "New project. The source location is empty."
                if existing:
                    source = Path(self.data["location"])
                    source.mkdir()
                    (source / "README.md").write_text("Local project")
                    expected = "Existing project. See the pinned source inventory and workflow investigation."
                result = intake.submit(self.root / str(existing), self.data)
                self.assertEqual(result["phase"], "review")
                self.assertIsNone(result["approval_path"])
                page = Path(result["review_path"]).read_text(encoding="utf-8")
                self.assertIn(expected, page)
                self.assertIn(literal, page)
                self.assertNotIn("R1234abcd-1", page)

    def test_onboarding_gate_is_not_product_evidence(self):
        scope = intake_draft()
        scope["project"]["qa_policy"] = "verification_required"
        scope["requirements"][0]["acceptance"][0]["expected"] = "Reject a payment without manager approval."
        row = cc.required_criteria(scope)[0]
        source = [dict(kind="request", source_ref_or_request_excerpt="brief", description=row["expected"])]
        gate = finding(row, "onboarding", "Local proposal", "Supervisor checks before dispatch")
        gate["invariant"] = "Wait for initial owner authorization."
        product = finding(row, "deferred", "Verify the application", "Attempt payment")
        reply = agent_review(scope, ["brief"], [gate, product])
        digest = ia.scope_digest(scope)
        with patch.object(intake.adoption, "codex_request", return_value=reply):
            result = qa.prepare_intake(scope, digest, source, self.control)
        self.assertTrue(ia.assess(result, scope, None))
        self.assertEqual(result["findings"][0]["invariant"], gate["invariant"])
        plan = ia.behavior_plan(scope, digest, result, source)["criteria"][0]
        self.assertEqual(plan["required_observations"], [
            dict(id="criterion:" + row["id"], description=row["expected"]),
            dict(id="finding:F2", description=product["invariant"])])

    def test_command_review_capacity(self):
        from supervisor import acceptance_planning
        scope = intake_draft()
        scope["project"]["qa_policy"] = "verification_required"
        row = scope["requirements"][0]["acceptance"][0]
        row.update(target=dict(platform="any", capability="cli"), expected="Convert every valid input.")
        with patch.object(acceptance_planning, "observer", return_value="available"):
            checks = acceptance_planning.assess(self.control, scope)
        limits = checks["CA"]["limits"]
        spec = cc.read_json(intake.ROOT/"supervisor/schemas/qa_command_intent.json")
        calls = spec["properties"]["cases"]["items"]["anyOf"][0]["properties"]["calls"]
        self.assertEqual(limits["scenarios_per_criterion"], 1)
        self.assertEqual(limits["stateless_examples"], calls["maxItems"])
        self.assertLessEqual(3 * (calls["maxItems"] + 1), limits["assertions"])
        self.assertLessEqual(calls["maxItems"] + 1, limits["commands"])

    def test_output_text_preserves_launch_and_quoted_filename(self):
        scope = intake_draft()
        scope["project"]["qa_policy"] = "verification_required"
        row = scope["requirements"][0]["acceptance"][0]
        goal = "Run python name.py and print data.txt."
        row.update(target=dict(platform="any", capability="cli"), expected=goal)
        source = [dict(kind="request", source_ref_or_request_excerpt="brief", description=goal)]
        reply = agent_review(scope, ["brief"], [])
        reply["criteria"]["CA"].update(requires_change=False, exact_output_text=["data.txt"])
        digest = ia.scope_digest(scope)
        with patch.object(intake.adoption, "codex_request", return_value=reply):
            result = qa.prepare_intake(scope, digest, source, self.control)
        plan = ia.behavior_plan(scope, digest, result, source)["criteria"][0]
        self.assertEqual(plan["literals"], ["data.txt"])
        self.assertEqual(plan["required_observations"][0]["description"], goal)
        link = dict(criterion_keys=[dict(criterion_id="CA", target_key=plan["target_key"])])
        step = dict(id="run", cwd=".", argv=["python", "name.py"])
        checks = [dict(link, step_id="run", operator="equals", source=k, expected=v)
                  for k, v in (("exit_code", 0), ("stdout", "data.txt\n"))]
        scenario = dict(link, method="local_command", steps=[step], assertions=checks)
        qa._behavior_selection(plan, scenario, False)
        checks[1]["expected"] = "name.py\n"
        with self.assertRaisesRegex(ValueError, "exact behavioral output"):
            qa._behavior_selection(plan, scenario, False)

    def test_windows_exit_obligation(self):
        scope = intake_draft()
        scope["project"]["qa_policy"] = "verification_required"
        goal = "Close the freshly opened window with Finish."
        row = scope["requirements"][0]["acceptance"][0]
        row.update(target=dict(platform="windows", capability="native"), expected=goal)
        source = [dict(kind="request", source_ref_or_request_excerpt="brief", description=goal)]
        reply = agent_review(scope, ["brief"], [])
        reply["criteria"]["CA"] = dict(transition="direct_exit", independent_trace=False,
                                        ui_text=[dict(text="Finish", requires_verbatim_text=True)])
        digest = ia.scope_digest(scope)
        with patch.object(intake.adoption, "codex_request", return_value=reply):
            review = qa.prepare_intake(scope, digest, source, self.control)
        oracle = ia.behavior_plan(scope, digest, review, source)
        qa.validate_intake_oracle(scope, digest, oracle)
        plan = oracle["criteria"][0]
        self.assertTrue(plan["direct_exit"])
        self.assertFalse(plan["requires_change"])
        self.assertEqual(plan["literals"], ["Finish"])
        with self.assertRaises(ia.InvalidReview):
            ia.validate_transition(plan, dict(platform="web", capability="browser"))
        plan["requires_change"] = True
        with self.assertRaises(ia.InvalidReview):
            qa.validate_intake_oracle(scope, digest, oracle)

    def test_ui_meaning_and_verbatim_text(self):
        scope = intake_draft()
        scope["project"]["qa_policy"] = "verification_required"
        goal = "Build Day Pass. Display the $9 daily rate and a button labeled Buy."
        criterion = scope["requirements"][0]["acceptance"][0]
        criterion.update(target=dict(capability="browser", platform="web"), expected=goal)
        source = [dict(kind="request", source_ref_or_request_excerpt="brief", description=goal)]
        reply = agent_review(scope, ["brief"], [])
        fields = reply["criteria"]["CA"]
        fields["ui_text"] = [dict(text=text, requires_verbatim_text=exact) for text, exact in
                             [("Day Pass", False), ("$9", False), ("Buy", True)]]
        digest = ia.scope_digest(scope)
        with patch.object(intake.adoption, "codex_request", return_value=reply):
            result = qa.prepare_intake(scope, digest, source, self.control)
        plan = ia.behavior_plan(scope, digest, result, source)["criteria"][0]
        self.assertEqual(plan["literals"], ["Buy"])
        self.assertEqual(plan["required_observations"][0]["description"], goal)
        # Full rendered labels are measurable. Required exact button text cannot drift.
        scenario = dict(method="browser", criterion_keys=[dict(criterion_id="CA", target_key=plan["target_key"])],
            actions=[dict(operation="navigate", path="/"),
                     dict(operation="assert", selector="#heading", operator="equal", expected="DAY PASS"),
                     dict(operation="assert", selector="#fee", operator="equal", expected="$9 per day"),
                     dict(operation="assert", selector="#purchase", operator="equal", expected="Buy"),
                     dict(operation="click", selector="#purchase"),
                     dict(operation="assert", selector="#fee", operator="equal", expected="Paid")])
        qa._behavior_selection(plan, scenario, False)
        scenario["actions"][3]["expected"] = "Maybe buy"
        with self.assertRaisesRegex(ValueError, "Buy"):
            qa._behavior_selection(plan, scenario, False)

    def test_nonsequential_review_ids(self):
        scope = intake_draft()
        scope["project"]["qa_policy"] = "final_with_disclosed_gaps"
        ids = ["C1", "C11", "C2"]
        for outcome, cid in zip(scope["requirements"], ids):
            outcome["acceptance"][0].update(id=cid, expected="Read " + cid)
        response = agent_review(scope, ["src"], [])
        response["criteria"]["C11"]["exact_output_text"] = ["C11"]
        with patch.object(intake.adoption, "codex_request", return_value=response) as request:
            result = qa.prepare_intake(scope, ia.scope_digest(scope),
                [dict(source_ref_or_request_excerpt="src")], self.control)
        self.assertEqual(request.call_args.args[1]["criterion_slots"], {k:k for k in ids})
        self.assertEqual({r["criterion_id"]:r["literals"] for r in result["criteria"]},
                         {"C1":[], "C11":["C11"], "C2":[]})
    def test_revision_reserves_all_original_ids(self):
        scope = intake_draft()
        scope["project"]["qa_policy"] = "verification_required"
        first, second, last = scope["requirements"]
        first["acceptance"][0].update(id="C1", target=dict(platform="any", capability="cli"))
        second["acceptance"][0]["id"] = "C2"
        last["id"] = "C3"
        before = deepcopy(scope)
        item = finding(cc.required_criteria(scope)[0], "defect", "Missing valid variant", "Cover it", "F1")
        history = ia.Revision([item], scope, False).history
        schema = cc.read_json(intake.ROOT/"supervisor/schemas/project_contract_v2.json")
        extra = dict(expected="Valid variant", target=dict(platform="any", capability="cli"))
        change = dict(outcome=first["outcome"], expected={"E1":"Complete first case"}, additional_criteria=[extra])
        response = dict(outcomes={"O1":change}, responses={"D1":"Included variant"})
        with patch.object(intake.adoption, "codex_request", return_value=response) as call:
            result = intake._repair(self.control, schema, dict(payload={}, read_scope={}), history)
            self.assertEqual(call.call_args.args[1]["criterion_slots"], {"O1":{"E1":"C1"}})
            self.assertEqual(scope, before)
            self.assertEqual(result["requirements"][1:], before["requirements"][1:])
            self.assertEqual(result["requirements"][0]["acceptance"],
                             [dict(first["acceptance"][0], expected="Complete first case"), dict(extra,id="C4")])
            cc.validate_contract(result)
            extra["id"] = "C2"
            with self.assertRaises(ValueError):
                intake._repair(self.control, schema, dict(payload={}, read_scope={}), history)
            del extra["id"]
            change["expected"].clear()
            with self.assertRaises(ValueError):
                intake._repair(self.control, schema, dict(payload={}, read_scope={}), history)

    def test_assumption_correction_requires_link_and_review(self):
        from supervisor.tests.test_engineering_plan import definition
        scope = definition()
        scope["assumptions"] = ["Use an external dependency", "Local delivery"]
        row = cc.required_criteria(scope)[0]
        item = finding(row, "defect", "Conflicting assumption", "Correct assumption", "F1")
        history = ia.Revision([item], scope, False).history
        schema = cc.read_json(intake.ROOT/"supervisor/schemas/project_contract_v2.json")
        original = scope["requirements"][0]
        expected = {f"E{i}": c["expected"] for i,c in enumerate(original["acceptance"], 1)}
        outcome = dict(outcome=original["outcome"], expected=expected, additional_criteria=[])
        correction = dict(assumption_slot="A1", defect_slot="D1", replacement="No external dependency")
        response = dict(outcomes={"O1":outcome}, responses={"D1":"Remove external dependency"},
                        assumption_corrections=[correction])
        with patch.object(intake.adoption, "codex_request", return_value=response):
            revised = intake._repair(self.control, schema, dict(payload={}, read_scope={}), history)
        self.assertEqual(revised["assumptions"], ["No external dependency", "Local delivery"])
        self.assertEqual(revised["requirements"], scope["requirements"])
        history["revised_scope_digest"] = ia.scope_digest(revised)
        result = review(revised, ["req"], [dict(item, status="resolved", reason="Dependency excluded")])
        with self.assertRaises(ia.InvalidReview):
            ia.assess(deepcopy(result), revised, dict(history, assumption_changes=[]))
        ia.assess(result, revised, history)
    def simulate(self, stall=False):
        draft = intake_draft()
        draft["objective"] = "Reliability first, offline planning, speech, microphone controls, persistent history and provider settings"
        a, b, c = [o["acceptance"][0] for o in draft["requirements"]]
        a.update(id="A7", expected="Deny revoked input")
        b.update(id="A8", expected="Continuously monitor private and background modes for unrelated input",
                 target={"platform": "windows", "capability": "native"})
        c.update(expected="Restore microphone settings on restart")
        def model(prompt, data, *args, **kwargs):
            self.assertIn(ia.SPEC, prompt)
            if "defects" in data:
                defect, = data["defects"]
                if not stall:
                    target = a if defect["criterion_id"] == "A7" else b
                    target["expected"] += ". " + defect["action"]
                changes = [o for o in data["reviewed_contract"]["requirements"]
                           if o["acceptance"][0]["id"] == defect["criterion_id"]]
                if not stall:
                    changes = deepcopy(changes)
                    changes[0]["acceptance"][0]["expected"] = target["expected"]
                change = dict(outcome=changes[0]["outcome"], expected={"E1":changes[0]["acceptance"][0]["expected"]},
                              additional_criteria=[])
                return dict(outcomes={"O1":change},
                            responses={"D1": target["expected"] if not stall else "No change"})
            if "scope_digest" not in data:
                return deepcopy(draft)
            scope = data["contract"]
            first, second, _ = cc.required_criteria(scope)
            history = data["previous_review_findings"]
            fields = args[0]["properties"]
            statuses = fields["findings"]["items"]["properties"]["status"]["enum"]
            self.assertEqual(set(statuses), {"advice", "defect", "decision", "deferred", "onboarding"})
            if not history:
                self.assertNotIn("dispositions", fields)
            else:
                slots = fields["dispositions"]["properties"]
                for key, prior in zip(data["prior_slots"],history["findings"]):
                    allowed = slots[key]["properties"]["status"]["enum"]
                    if prior["status"] == "deferred":
                        self.assertEqual(allowed, ["deferred"])
                    if prior["status"] == "defect":
                        self.assertIn("resolved", allowed)
            if history:
                self.assertTrue(history["responses"])
                self.assertNotIn("previous_contract", history)
                self.assertEqual(data["scope_digest"], ia.scope_digest(scope))
            issues = [finding(first, "defect", "Sequential denial misses overlapping revocation",
                              "Inspect both responses, dispatch order, target and consent with zero transient unauthorized input")]
            issues.append(finding(second, "deferred", "Need Windows trace", "Observe native events",
                                  "monitor"))
            if "both responses" in first["expected"]:
                issues[0].update(status="resolved", reason="Both responses and event order are explicit")
                issues.append(finding(first, "advice", "Already requires both responses", "Retain ordering", "reminder"))
                issues.append(finding(second, "defect", "A no-op passes privacy", "Require selected-window change"))
                if "selected-window" in second["expected"]:
                    issues[-1].update(status="resolved", reason="Selected-window control now mandatory")
                    self.assertIn("F2", [f["id"] for f in history["findings"]])
            for i,item in enumerate(issues,1):
                item["id"] = f"F{i}"
                del item["target_key"]
            slots = data.get("prior_slots", {})
            by_id = {f["id"]: f for f in issues}
            reply = agent_review(scope, data["source_ids"], [f for f in issues if f["id"] not in slots.values()])
            if slots:
                reply["dispositions"] = {key: {k: by_id[fid][k] for k in ("status", "reason", "action")}
                                         for key, fid in slots.items()}
            return reply
        with patch.object(intake.adoption, "codex_request", side_effect=model):
            return intake.submit(self.control, self.data)

    def test_disposable_submit_three_passes(self):
        result = self.simulate()
        self.assertEqual(result["phase"], "review")
        self.assertEqual(result["project_name"], "Assistant")
        self.assertIsNone(result["approval_path"])
        directory = intake.intake_dir(self.control)
        self.assertEqual(len(list(directory.glob("assurance-reviews/*.json"))), 3)
        self.assertIn("no-op", cc.read_json(directory / "assurance-rejection-2.json")["reason"])
        digest = result["current_review_sha256"]
        html = intake.review(self.control, result["intake_id"], digest)
        self.assertIn(b"offline planning", html)
        self.assertIn(b"finding:F2", html)
        with self.assertRaisesRegex(ValueError, "Stale"):
            intake.approve(self.control, result["intake_id"], "0" * 64)
        scope = cc.read_json(intake._revision(self.control, digest) / "contract.json")
        ia.verify(scope)
        ref = scope["project"]["assurance"]["oracle_ref"]
        row = cc.required_criteria(scope)[1]
        assignment = {"criteria": [row], "test_scope": {"oracle_ref": ref}}
        scenario = dict(criterion_keys=[{"criterion_id": "A8", "target_key": row["target_key"]}],
                        oracle_observation_ids=["criterion:A8", "finding:F2"], method="component")
        with self.assertRaisesRegex(ValueError, "method"):
            qa.oracle_selection(assignment, scenario)
        with self.assertRaisesRegex(ValueError, "registered"):
            qa.oracle_selection(assignment, dict(scenario, method="native"))
        check = dict(method="native", platform="windows", definition={"actions": []})
        with self.assertRaisesRegex(ValueError, "instrumentation"):
            qa.approved_oracle_selection(assignment, check, [row])
        # A separately registered interactive observer may supply measured readings together.
        import json
        job = {"mode": "interactive", "probe": ["{app}"], "observation": {
            "stream": "stdout", "operator": "equal", "expected": "{}"}}
        check["definition"] = {"guest_job": job}
        report = dict(before="blank", after="blank", events=[{"target":"selected"}], complete=True)
        job["observation"]["expected"] = json.dumps(report)
        with self.assertRaisesRegex(ValueError, "positive change"):
            qa.approved_oracle_selection(assignment, check, [row])
        job["observation"]["expected"] = json.dumps(dict(report, after="painted"))
        qa.approved_oracle_selection(assignment, check, [row])
        Path(ref["path"]).write_bytes(b"{}")
        with self.assertRaises(ValueError):
            ia.verify(scope)

    def test_simple_path_and_changed_review(self):
        draft = intake_draft()
        draft["requirements"] = draft["requirements"][:1]
        self.data.update(objective="Print a greeting", references=[])
        def model_reply(prompt, data, *args, **kwargs):
            if "scope_digest" in data:
                return agent_review(data["contract"], data["source_ids"], [])
            return deepcopy(draft)
        with patch.object(intake.adoption, "codex_request", side_effect=model_reply) as model:
            first = intake.submit(self.control, self.data)
            old = first["current_review_sha256"]
            draft["objective"] = "Print a greeting in French"
            second = intake.clarify(self.control, first["intake_id"], "In French", old)
        self.assertEqual(model.call_count, 4)
        self.assertNotEqual(old, second["current_review_sha256"])
        with self.assertRaisesRegex(ValueError, "Stale"):
            intake.approve(self.control, first["intake_id"], old)

    def test_no_progress_stops_with_action(self):
        with self.assertRaisesRegex(ia.Revision, "No review progress.*A7.*Inspect both"):
            self.simulate(True)
        status = intake.status(self.control)
        self.assertEqual((status["phase"], status["review_pass"]), ("error", 2))
        self.assertIsNone(status["current_review_sha256"])

    def test_independent_authority_question(self):
        self.data["objective"] = "Build a persistent service with optional publishing"
        def model(prompt, data, *args, **kwargs):
            if "questions" in data:
                return {"Q1": dict(question="Where should the build go?", recommended="Prepare locally.",
                                   reason="The destination is unconfirmed.", alternatives=["Prepare a staging plan."])}
            if "scope_digest" not in data:
                return intake_draft()
            row = cc.required_criteria(data["contract"])[0]
            question = finding(row, "decision", "Destination authority absent", "May delivery publish to the named host?")
            del question["target_key"]
            return dict(coverage=None, criteria=None, findings=[{k:v for k,v in question.items() if k!="id"}])
        with patch.object(intake.adoption, "codex_request", side_effect=model):
            result = intake.submit(self.control, self.data)
        self.assertEqual(result["phase"], "clarification")
        self.assertIn("publish", result["question"])
        self.assertEqual(result["questions"], ["May delivery publish to the named host?"])
        self.assertEqual(result["decisions"][0]["recommended"], "Prepare locally.")
        with self.assertRaises(ValueError):
            intake.approve(self.control, result["intake_id"], result["current_review_sha256"])

    def test_decision_cannot_hide_a_contract_defect(self):
        scope = cc.validate_contract(contract())
        a,b,_ = cc.required_criteria(scope)
        items = [finding(a,"decision","Two possible formats","Which format?"),
                 finding(b,"defect","A no-op meets the requirement","Require an effect")]
        with self.assertRaises(ia.Revision) as blocked:
            ia.assess(review(scope,[],items),scope,None)
        self.assertEqual(blocked.exception.history["findings"],items)
        self.assertFalse(scope["unknowns"])

    def test_stale_malformed_and_disappearing_issues(self):
        scope = cc.validate_contract(contract())
        row = cc.required_criteria(scope)[0]
        f = finding(row, "defect", "Missing positive effect", "Add a positive control")
        prior = dict(findings=[f], previous_contract=deepcopy(scope), previous_scope_digest=ia.scope_digest(scope),
                     revised_scope_digest=ia.scope_digest(scope))
        result = dict(scope_digest=ia.scope_digest(scope), coverage=[], criteria=[], findings=[f])
        for invalid in [dict(result, scope_digest="stale"), dict(result, concerns=["bad"]),
                        dict(result, findings=[]), dict(result, findings=[dict(f, id="renamed")]),
                        dict(result, findings=[dict(f, target_key="other")]),
                        dict(result, findings=[dict(f, status="resolved")]),
                        dict(result, findings=[dict(f, status="advice")])]:
            with self.assertRaises(ValueError):
                ia.assess(invalid, scope, prior)
        prior["findings"] = [dict(f, status="resolved")]
        with self.assertRaisesRegex(ValueError, "Reopening"):
            ia.assess(dict(result, findings=[dict(f, status="reopened")]), scope, prior)
        scope["roadmap"][0]["outcomes"][0]["acceptance"][0]["expected"] += " optional"
        prior["revised_scope_digest"] = ia.scope_digest(scope)
        with self.assertRaises(ia.Revision):
            ia.assess(dict(result, scope_digest=ia.scope_digest(scope),
                           findings=[dict(f, status="reopened", reason="Now optional")]), scope, prior)

    def test_deferred_evidence_admission_and_completion(self):
        scope = contract()
        scope["roadmap"] = scope["roadmap"][:1]
        scope["objective"] = "Persistent service with permissions. Print EXACT."
        scope["roadmap"][0]["outcomes"][0]["acceptance"][0]["expected"] = (
            "After activation the lamp changes from dark to amber. Revocation denies consent. Print EXACT.")
        scope = cc.validate_contract(scope)
        row, = cc.required_criteria(scope)
        result = review(scope, ["user-objective"], [
            finding(row, "deferred", "Wording depends on implementation", "Assert denial")])
        state = dict(context=[], objective=scope["objective"], conversation=[])
        for invalid in (dict(result, criteria=[]), dict(result, scope_digest="stale"),
                        dict(result, findings=[dict(result["findings"][0], observation_ids=["missing"])])):
            with patch.object(qa, "prepare_intake", return_value=invalid), self.assertRaises(ia.InvalidReview):
                ia.prepare(self.control, deepcopy(scope), state, [], self.control)
        with patch.object(qa, "prepare_intake", return_value=result):
            scope = ia.prepare(self.control, scope, state, [], self.control)
        ref = scope["project"]["assurance"]["oracle_ref"]
        candidate = dict(source_id="src", tree_id="tree", candidate_id="build", manifest_sha256="1"*64,
                         identity_file="identity", proof_path=None)
        keys = [dict(criterion_id="CA", target_key="any")]
        binding = dict(schema_version=1, project_id="demo", contract_sha256=cc.contract_sha256(scope),
                       assignment_id="qa1", sprint_id="A", operation_id="op", attempt_no=1,
                       parent_assignment_id=None, department="qa", purpose="sprint", baseline=candidate,
                       candidate=candidate, criterion_keys=keys, authority_sha256="2"*64,
                       workspace_root=str(self.root), created_at=governance.utc())
        def save(name, data):
            path = self.root / name
            governance.atomic(path, data)
            return evidence.reference(path)
        context = dict(project=dict(id="demo", objective=scope["objective"], contract_ref=save("scope", scope),
                                    context_refs=[]), candidate=candidate,
                       delivery=dict(target="local", instructions="Run lamp", artifacts=[]),
                       test_scope=dict(candidate_read_only=True, authority_ref=save("authority", scope["authority"]),
                                       scratch_root=str(self.root), oracle_ref=ref))
        assignment = qa.make_assignment(scope, binding, save("binding", binding), context)
        reader = SimpleNamespace(contract=scope, config={}, current_oracle=lambda: cc.read_json(ref["path"]),
                                 configuration_sha256=lambda: "3"*64,
                                 verify_evidence=lambda r: Path(r["path"]).parent == self.root)
        scenario = dict(id="lamp", method="component", criterion_keys=keys, timeout_seconds=20,
                        oracle_observation_ids=["criterion:CA", "finding:CA"], steps=[], assertions=[])
        receipt = dict(qa._header(assignment), candidate=candidate, method="component", actions=[],
                       criterion_keys=[dict(keys[0], definition_sha256=governance.digest(row))],
                       status="passed", evidence_refs=[], fixture_refs=[], native_refs=[], worker_refs=[],
                       started_at=governance.utc(), finished_at=governance.utc(), boundary_released=True,
                       configuration_sha256="3"*64, environment_ref=save("env", dict(
                           method="component", configuration_sha256="3"*64)))
        measurements = {}
        for command, output in [("read", "lamp dark"), ("switch", ""), ("activate", "lamp amber"),
                                ("revoke", "Consent was denied"), ("label", "EXACT")]:
            step = dict(id=command, argv=["python", "lamp.py", "read" if command == "activate" else command], cwd=".")
            scenario["steps"].append(step)
            path = self.root / (command + ".log")
            path.write_text(output)
            log = evidence.reference(path)
            receipt["evidence_refs"].append(log)
            receipt["worker_refs"].append(save(command, dict(state="released", job_drained=True,
                command_result={"appcontainer_capability_count": 0})))
            receipt["actions"].append(dict(step, exit_code=0, log_ref=log))
            for source, expected in (("exit_code", 0), ("stdout", output)):
                if source == "stdout" and command == "switch":
                    continue
                key = command + source
                scenario["assertions"].append(dict(id=key, step_id=command, source=source, operator="equals",
                                                   expected=expected, criterion_keys=keys))
                measurements[key] = dict(actual=expected, expected=expected, passed=True)
        for index, value in ((4, "lamp dark"), (8, "exact"), (5, -1)):
            bad = deepcopy(scenario)
            bad["assertions"][index]["expected"] = value
            with self.assertRaises(ValueError):
                qa.oracle_selection(assignment, bad)
        receipt.update(qa.oracle_selection(assignment, scenario))
        receipt.update(assertion_request=dict(scenario=scenario, measurements=measurements),
                       assertion_sha256=governance.digest(scenario))

        def seal(payload):
            return save("receipt", dict(payload, observation_id=governance.digest(payload)))

        reader.cycle = self.root
        reader.verify_evidence = lambda r: Path(r["path"]).is_relative_to(self.root)
        def inspect(role, schema, prompt, task):
            self.assertEqual((role, schema), ("qa", "qa_gap_review"))
            return {"summary": "Cannot exercise lamp.py without a runtime."}
        reader.invoke = inspect
        unavailable = qa.execute(assignment, reader)
        self.assertIn("Static inspection only", unavailable["results"][0]["observed"])
        self.assertEqual(unavailable["status"], "blocked")
        self.assertIn("could not be independently tested", unavailable["results"][0]["observed"])
        # Script the independent judgment, leaving measurement and admission checks real.
        def judge(role, schema, prompt, task):
            self.assertEqual((role, schema), ("qa", "qa_behavior_review"))
            m, = task["measurements"]
            answer = m["request"]["measurements"]["revokestdout"]["actual"]
            return {"judgments": [dict(measurement_id=m["measurement_id"], obligations=[
                dict(id=o["id"], established=answer == "Consent was denied",
                     reason="Observed denial" if answer == "Consent was denied" else "Denial not established")
                for o in m["behavior"]["required_observations"]])]}
        reader.invoke = judge
        def assess(payload):
            selected = {qa._target_key(row): qa._row(row, "passed", "Measured",
                        [{"evidence_refs": [seal(payload)]}])}
            qa._judge(assignment, reader, selected, {"CA": cc.read_json(ref["path"])["criteria"][0]})
            return selected[qa._target_key(row)]
        for text in ("Consent was not denied", "Hello", "0", "true"):
            wrong = deepcopy(receipt)
            request = wrong["assertion_request"]
            request["measurements"]["revokestdout"].update(actual=text, expected=text)
            request["scenario"]["assertions"][6]["expected"] = text
            wrong["assertion_sha256"] = governance.digest(request["scenario"])
            self.assertEqual(assess(wrong)["status"], "blocked")
        judged = assess(receipt)
        ledger = dict(status="passed", candidate_manifest_sha256=candidate["manifest_sha256"],
                      current_evidence=judged["observations"][0]["evidence_refs"][0])
        receipt["behavior_review"] = cc.read_json(ledger["current_evidence"]["path"])["behavior_review"]
        self.assertEqual(evidence.admit(assignment, ledger["current_evidence"], reader)["status"], "passed")
        from supervisor import sprint_state
        approval = dict(schema_version=1, project_id="demo", intake_id="test", approved_by="fixture",
                        source_root=str(self.root), source_id=None, request_id="fixture", approved_at=governance.utc(),
                        contract_sha256=binding["contract_sha256"], review_sha256="5"*64, context_manifest_sha256="6"*64)
        snapshot = sprint_state.initialize(scope, "demo", save("approval", approval), candidate)
        snapshot["sprints"]["A"].update(disposition="accepted", outcome_dispositions={"OA": "implemented"},
                                        accepted_candidate=candidate)
        reader.read_ref = lambda ref: cc.read_json(ref["path"])
        reader.verified_delivery = lambda *args: [context["delivery"]]
        reader.verify_gates = lambda *args: dict(verified=True, integration=[], release=[])

        def evaluate():
            snapshot["criteria"][cc.criterion_key(row)].update(ledger)
            return completion.evaluate(scope, approval, snapshot, candidate, reader)

        decision = evaluate()
        self.assertEqual(decision["status"], "complete", decision["reason"])
        crash = deepcopy(receipt)
        crash["actions"][3]["exit_code"] = -1
        placeholder = deepcopy(receipt)
        fake = self.root / "placeholder.log"
        fake.write_text("Hello")
        placeholder["actions"][3]["log_ref"] = placeholder["evidence_refs"][3] = evidence.reference(fake)
        request = placeholder["assertion_request"]
        request["scenario"]["assertions"][6]["expected"] = "Hello"
        request["measurements"]["revokestdout"].update(actual="Hello", expected="Hello")
        placeholder["assertion_sha256"] = governance.digest(request["scenario"])
        unreviewed = dict(receipt)
        del unreviewed["behavior_review"]
        for corrupted in [crash, placeholder, unreviewed, dict(receipt, oracle_observation_ids=["lit"]), dict(receipt, worker_refs=[]),
                          dict(receipt, oracle_sha256="4"*64)]:
            ledger["current_evidence"] = seal(corrupted)
            with self.assertRaises(ValueError):
                evidence.admit(assignment, ledger["current_evidence"], reader)
            self.assertEqual(evaluate()["status"], "qa_required")
        ledger["current_evidence"] = seal(receipt)
        (self.root / "revoke.log").unlink()
        self.assertEqual(evaluate()["status"], "qa_required")

    def test_integrity_and_routing(self):
        from supervisor.local_service import validate
        import json
        for extra in [dict(plan_only=True), dict(commands_file="ignored"),
                      dict(target_platform="windows", allowed_platforms=["linux"])]:
            with self.assertRaises(ValueError):
                validate(dict(self.data, **extra))
        matrix = self.root / "requirements.json"
        matrix.write_text(json.dumps([{"id":"OA","expected":"one"},{"id":"OA","expected":"two"}]))
        with patch.object(intake.adoption, "codex_request") as model, self.assertRaisesRegex(ValueError, "duplicate"):
            intake.submit(self.control, dict(self.data, acceptance_matrix=str(matrix)))
        model.assert_not_called()
        draft = intake_draft()
        draft["requirements"] = draft["requirements"][:1]
        with patch.object(intake.adoption, "codex_request", side_effect=lambda *a, **kw: deepcopy(draft)), \
                self.assertRaisesRegex(ValueError, "requested acceptance target"):
            intake.submit(self.control, dict(self.data, target_platform="windows"))
        draft["project"]["qa_policy"] = "verification_required"
        self.assertFalse(ia.risk_factors(draft, "Install a CLI to capitalize text"))
        draft["authority"]["destructive_actions"] = [{"operation":"delete","target":"fixture"}]
        self.assertTrue(ia.risk_factors(draft, "Print a greeting"))
        draft["authority"].clear()
        draft["authority"]["local_execution"] = True
        draft["requirements"][0]["acceptance"][0]["expected"] = "Persist consent"
        self.assertTrue(ia.risk_factors(draft, "Print a greeting"))

    def test_mixed_capabilities_and_unverified_handoff(self):
        scope = contract()
        rows = cc.required_criteria(scope)[:2]
        rows[1]["target"] = {"platform": "windows", "capability": "native"}
        runtime = SimpleNamespace(config={"execution_worker": {"root": "synthetic"}})
        eligible, blocked = qa._available({"criteria": rows}, runtime, {}, {}, {})
        self.assertEqual(eligible, rows[:1])
        self.assertIn(qa._target_key(rows[1]), blocked)
        stage = {"stage": str(self.root), "identity": {"manifest_sha256": "a"*64},
                 "delivery": {"instructions": "Read the guide"}}
        state = {"sprints": {"B": {"retained_candidate": stage}},
                 "criteria": {"CB": {"criterion_id": "CB", "target_key": "windows", "status": "blocked",
                                     "candidate_manifest_sha256": "a"*64, "disposition_reason": "Missing observer"}}}
        handoff = completion.unverified_delivery(state)
        self.assertEqual(handoff["status"], "unverified")
        self.assertEqual(handoff["missing"][0]["criterion_id"], "CB")
        state["criteria"]["CB"]["candidate_manifest_sha256"] = "b"*64
        self.assertIsNone(completion.unverified_delivery(state))
