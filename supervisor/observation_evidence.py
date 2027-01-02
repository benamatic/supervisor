"""Independent QA receipts and conservative candidate applicability."""
import hashlib
from pathlib import Path

from supervisor import governance
from supervisor.project_contract import read_json, validate_message


def reference(path):
    path = Path(path).resolve(strict=True)
    return {"path": str(path), "sha256": hashlib.sha256(path.read_bytes()).hexdigest()}


def _measured_receipt(ref, runtime):
    path = Path(ref["path"])
    if not runtime.verify_evidence(ref) or path.resolve(strict=True) != path or reference(path) != ref:
        raise ValueError("Untrusted observation reference")
    receipt = validate_message("qa_observation", read_json(path))
    payload = dict(receipt)
    identity = payload.pop("observation_id")
    if identity != governance.digest(payload):
        raise ValueError("Observation identity mismatch")
    if not receipt["boundary_released"]:
        raise ValueError("Observation boundary remains owned")
    refs = [receipt["environment_ref"], *receipt["fixture_refs"], *receipt["evidence_refs"],
            *receipt["worker_refs"], *receipt["native_refs"]]
    for item in refs:
        if not runtime.verify_evidence(item) or reference(item["path"]) != item:
            raise ValueError("Invalid observation evidence")
    for item in receipt["worker_refs"]:
        worker = read_json(item["path"])
        if worker.get("state") != "released" or worker.get("job_drained") is not True or worker.get("unsafe"):
            raise ValueError("Worker boundary was not released and drained")
    _verify_measurement(receipt, runtime)
    return receipt


def verify_receipt(ref, runtime):
    receipt = _measured_receipt(ref, runtime)
    if receipt.get("feedback_only"):
        raise ValueError("Feedback observations cannot establish acceptance")
    contract = getattr(runtime, "contract", None)
    if contract:
        verify_plan(receipt, contract, runtime)
    return receipt


def viewport_width(action):
    """A browser viewport gesture never dispatches input to a product control."""
    if action.get("operation") != "click" or not action["selector"].startswith("viewport:"):
        return None
    width = action["selector"][9:]
    if not width.isascii() or not width.isdecimal() or not 320 <= int(width) <= 1920:
        raise ValueError("Invalid browser viewport width")
    return int(width)
def browser_requests(receipt):
    """Recheck the registered observer's cumulative counts for every browser action."""
    refs = receipt["native_refs"]
    if len(refs) != 1 or reference(refs[0]["path"]) != refs[0]:
        raise ValueError("Browser request evidence changed")
    results = read_json(refs[0]["path"])["results"]
    actions = receipt["assertion_request"]["dynamic_browser"]["actions"]
    if len(results) != len(actions):
        raise ValueError("Browser request trace is incomplete")
    previous = 0
    ordered, timeline = [], []
    for action, result in zip(actions, results):
        counts = result.get("request_counts") or {}
        local, external = counts.get("local"), counts.get("external")
        if type(local) is not int or type(external) is not int or local < previous or external != 0:
            raise ValueError("Missing browser measurements or external requests observed")
        events = result.get("request_events", [])
        if (len(events) != local or events[:previous] != ordered
                or result.get("routing") != "same-origin only, other routes aborted, service workers blocked"
                or any(e.get("sequence") != i or e.get("scope") != "local" for i,e in enumerate(events, 1))):
            raise ValueError("Browser request event sequence is incomplete")
        ordered = events
        timeline.append(dict(action_index=len(timeline), local=local, external=external,
                             actual=result.get("actual","")[:500], screenshot_sha256=result.get("screenshot_sha256"),
                             bounds=result.get("bounds"), viewport=result.get("viewport"), font=result.get("font"),
                             visible=result.get("visible"), enabled=result.get("enabled"),
                             center_exposed=result.get("center_exposed"),sample_count=result.get("sample_count"),
                             active_element=result.get("active_element"),click_trial=result.get("clickable")))
        if "layout" in result:
            layout = result["layout"]
            if (not isinstance(layout, dict) or set(layout) != {"client", "scroll"}
                    or any(type(n) is not int or n < 0 for n in layout.values())):
                raise ValueError("Invalid browser layout readings")
            timeline[-1]["layout"] = layout
        if (width := viewport_width(action)) and result.get("passed"):
            if (result.get("operation") != "click" or not result.get("layout")
                    or result.get("viewport_width") != width or (result.get("viewport") or {}).get("width") != width):
                raise ValueError("Browser viewport measurement mismatch")
            timeline[-1]["viewport_width"] = width
        if result.get("operation") == "state" and "output" in result:
            output = result["output"]
            if not isinstance(output, str):
                raise ValueError("Invalid browser state output")
            timeline[-1].update(state_output=output[:500],
                state_complete=result.get("output_complete") is True and len(output) <= 500)
        if result.get("operation") == "click" and result.get("displayed_text"):
            timeline[-1]["displayed_text"] = result["displayed_text"][:12]
        if "enabled_buttons" in result:
            buttons = result["enabled_buttons"]
            if (result.get("operation") not in ("navigate", "click") or not isinstance(buttons, dict)
                    or len(buttons) > 12 or any(not isinstance(k,str) or not k.startswith("role:button:")
                    or not k[12:].strip() or len(k) > 132 or type(v) is not bool for k,v in buttons.items())):
                raise ValueError("Invalid browser button readings")
            timeline[-1]["enabled_buttons"] = buttons
        if "checked_choices" in result:
            states = result["checked_choices"]
            if (result["operation"] not in ("navigate", "click") or not isinstance(states, dict)
                    or len(states) > 24 or any(not k.startswith(("role:checkbox:", "role:radio:"))
                    or len(k) > 150 or type(v) is not bool for k,v in states.items())):
                raise ValueError("Invalid browser choice readings")
            timeline[-1]["checked_choices"] = states
        previous = local
    if not previous:
        raise ValueError("No local navigation was measured")
    return dict(local=previous, external=0, routing=results[-1]["routing"],
                offline_assets=all(r.get("offline_assets") is True for r in results),
                direct_file_entry=all(r.get("direct_entry") is True for r in results),
                archive_scan=next((r["archive_scan"] for r in results if r.get("archive_scan")), None),
                events=ordered, after_each_action=timeline)


def _sent_click(action, reading):
    if (action["operation"] != "click" or not reading.get("passed")
            or reading.get("action_sha256") != governance.digest(action)
            or reading.get("input_backend") != "guest_launcher" or reading.get("tool_reply") != "sent"):
        raise ValueError("Unbound Windows launcher input")


def _exit_screen(actions, readings, index):
    screen = dict(operation="assert", selector="screen", operator="contains", expected="Relaunch")
    if (index < 2 or len(actions) != len(readings) or index >= len(actions) or actions[index] != screen
            or actions[index-1].get("selector") in ("point:1:1", "point:1:120")
            or not readings[index].get("passed") or "Relaunch" not in readings[index].get("actual", "")
            or readings[index].get("action_sha256") != governance.digest(screen)):
        raise ValueError("Unbound launcher screen")
    _sent_click(actions[index-1], readings[index-1])


def session_boundaries(facts, actions=None, readings=None):
    """Bind observed exits to launcher inputs or a final confirmed closure."""
    boundaries = [dict(exit_sample=i, token=f["token"], exit_storage=f["storage"],
                       following_sample=i+1 if i+1 < len(facts) else None,
                       following_action=facts[i+1]["action"] if i+1 < len(facts) else None)
                  for i,f in enumerate(facts) if f["action"] == -1]
    if actions is None:
        return boundaries
    targets = {"point:1:1": "same_user", "point:1:120": "other_user"}
    clicks = [(i,a) for i,a in enumerate(actions)
              if a["operation"] == "click" and a.get("selector") in targets]
    if boundaries and boundaries[-1]["following_sample"] is None:
        _exit_screen(actions, readings, len(actions)-1)
        if boundaries[-1]["token"] != "exited" or facts[-1].get("account_sink") != "none":
            raise ValueError("Unbound final exit observation")
        clicks.append((len(actions)-2, actions[-2]))
    if len(clicks) != len(boundaries) or len(actions) != len(readings):
        raise ValueError("Missing Windows launcher evidence")
    for boundary, (index, action) in zip(boundaries, clicks):
        reading = readings[index]
        _sent_click(action, reading)
        boundary["launcher"] = dict(action=index, target=targets.get(action["selector"], "exit"),
            selector=action["selector"], action_sha256=reading["action_sha256"],
            input_backend=reading["input_backend"], tool_reply=reading["tool_reply"])
    return boundaries
def profile_observations(receipt, native, readings):
    """Reopen the measurements bound to each actual frame and pre-relaunch event."""
    from supervisor.desktop_tools import profile_key, launcher_readings, is_launcher
    request=receipt["assertion_request"]
    scenario=request["dynamic_desktop"]
    screens = launcher_readings(scenario["steps"])
    name=scenario.get("local_text_file")
    switches = [i for i,step in enumerate(scenario["steps"])
                if step["verb"]=="click" and step["label"]=="point:1:120"]
    if switches and (len(switches)<2 or not name):
        raise ValueError("Require a measured return to the first user")
    facts=request.get("profile_samples",[])
    if name:
        profile_key(name)
    elif not facts and not screens:
        return []
    for item in facts:
        if name and item.get("storage") == "unmeasured":
            raise ValueError("Missing requested storage measurement")
        if not name and (item.get("storage") != "unmeasured" or not item.get("system")):
            raise ValueError("Invalid system-only guest sample")
    order=[]
    for i,step in enumerate(scenario["steps"]):
        if step["verb"]=="expect" and step["label"].startswith("readout"):
            order.append((i,readings[i]["screenshot_sha256"]))
        if is_launcher(step):
            if i-1 in screens:
                _exit_screen(receipt["actions"], readings, i-1)
            order.append((i,None))
    if len(scenario["steps"])-1 in screens:
        order.append((len(scenario["steps"])-1, None))
    if (not order or len(order)!=len(facts) or len({item["user_sha256"] for item in facts})!=(2 if switches else 1)
            or not any(frame for _,frame in order)):
        raise ValueError("Incomplete guest profile sequence")
    observations=[]
    identities={}
    last=-1
    origin=None
    for (index,frame),item in zip(order,facts):
        if "copied_spaces" in item:
            count=item["copied_spaces"]
            steps=scenario["steps"][last+1:index]
            copies=[j for j,s in enumerate(steps) if s["verb"]=="key" and s["value"]=="ctrl+c"]
            if (item.get("copy_terminator") not in ("none","lf","crlf")
                    or type(count)!=int or not 1<=count<=32 or len(copies)!=1 or copies[0]==0 or not frame
                    or [(s["verb"],s["label"],s["value"]) for s in steps[copies[0]-1:copies[0]+1]]!=[
                        ("key","focus","ctrl+a"),("key","focus","ctrl+c")]):
                raise ValueError("Unbound space measurement")
        for point in item.get("window_points",[]):
            step=point["action"]
            if not last<step<index or scenario["steps"][step]["verb"]!="click":
                raise ValueError("Unbound window point")
            label=scenario["steps"][step]["label"]
            if not label.startswith("point:") or label in ("point:1:1","point:1:120"):
                raise ValueError("Unexpected window point")
            x,y=map(int,label.split(":")[1:])
            origin=origin or point["origin"]
            a,b,c,d=origin
            l,t,r,h=point["window"]
            proof=point.get("verified_target",{})
            expected=[l+x-a,t+y-b]
            if proof.get("resolution")=="unique-name":
                bx,by,bw,bh=proof["bounds"]
                if (not proof["enabled"] or not proof.get("name_sha256")
                        or proof["role"] not in ("Edit","Button","CheckBox","RadioButton","ComboBox","ListItem")):
                    raise ValueError("Missing live target identity")
                expected=[bx+bw//2,by+bh//2]
            if (origin!=point["origin"] or not (a<=x<c and b<=y<d)
                    or (r-l,h-t)!=(c-a,d-b) or point["point"]!=expected
                    or not (l<=expected[0]<r and t<=expected[1]<h)):
                raise ValueError("Mismatched window point")
        last=index
        session=sum(s<index for s in switches)
        user=item["user_sha256"]
        if frame:
            identities.setdefault(session,user)
        if switches and (identities.get(session)!=user or user!=identities.get(session % 2)
                         or (session==1 and user==identities.get(0))):
            raise ValueError("Unverified Windows user transition")
        if (item["lease"]!=native["lease"] or item["action"]!=(index if frame else -1) or item["screenshot"]!=frame
                or (item["token"]=="exited")!=(frame is None)):
            raise ValueError("Unbound guest profile reading")
        hashes=item["storage"].split(":") if name else (None, None)
        matches=[]
        exact=[]
        for i,reading in enumerate(readings):
            if i>index:
                break
            if "actual" in reading and receipt["actions"][i].get("selector")=="screen:readout":
                digest=hashlib.sha256(reading["actual"].encode("utf-8")).hexdigest()
                if digest==hashes[-1]:
                    matches.append(i)
                if digest==hashes[0]:
                    exact.append(i)
        observations.append(dict(item,exact_utf8_matches=exact,lf_matches=matches))
    if switches and len(identities)!=len(switches)+1:
        raise ValueError("Missing Windows session readings")
    if screens:
        session_boundaries(observations, receipt["actions"], readings)
    return observations


def screens(receipt, plan):
    """Review the full observed text, including surrounding negations and failed controls."""
    ref, = receipt["native_refs"]
    if reference(ref["path"]) != ref:
        raise ValueError("Desktop evidence changed")
    native = read_json(ref["path"])
    result, = native["results"]
    readings = result["receipt"]["visual_results"]
    if "dynamic_desktop" in receipt.get("assertion_request",{}):
        profile_observations(receipt,native,readings)
    visible = [dict(index=i, text=item["actual"], screenshot=item["screenshot_sha256"])
               for i,item in enumerate(readings) if "actual" in item]
    if plan["requires_change"] and "dynamic_desktop" in receipt["assertion_request"]:
        from supervisor.desktop_tools import require_readout_change
        require_readout_change(receipt["assertion_request"]["dynamic_desktop"]["steps"])
    if not visible or (plan["requires_change"] and not any(
            a["text"] != b["text"] and a["screenshot"] != b["screenshot"] and
            any(step["operation"] in ("click","double_click","right_click","drag","type","key","app_close","scroll") for step in receipt["actions"][a["index"]+1:b["index"]])
            for a in visible for b in visible if a["index"] < b["index"])):
        raise ValueError("Visible evidence does not establish a changed state")
    return visible


def failure_screens(receipt):
    """Demand the same measured divergence on two different overlays."""
    trials = []
    leases = set()
    for ref in receipt["native_refs"]:
        if reference(ref["path"]) != ref:
            raise ValueError("Changed desktop failure evidence")
        result, = read_json(ref["path"])["results"]
        job = result["receipt"]
        leases.add(job["lease"])
        rows = job["visual_results"]
        if not rows or rows[-1].get("passed") is not False or not any(
                a["operation"] in ("click","double_click","right_click","drag","type","key","app_close","scroll") for a in receipt["actions"][:len(rows)-1]):
            raise ValueError("No measured desktop interaction before the divergence")
        trial = []
        for i, reading in enumerate(rows):
            action = receipt["actions"][i]
            frame = dict(index=i, action=action, screenshot=reading["screenshot_sha256"])
            if action["operation"] != "assert":
                frame["guest_input_sent"] = reading["passed"]
            else:
                frame["text"] = reading["actual"]
            trial.append(frame)
        trials.append(trial)
    if len(leases) != 2 or len(trials) != 2 or len(trials[0]) != len(trials[1]):
        raise ValueError("Desktop failure did not repeat at the same action")
    return trials


def require_judgment(review, identity, ids):
    matches = [r for r in review["judgments"] if r["measurement_id"] == identity]
    if len(matches) != 1 or sorted(o["id"] for o in matches[0]["obligations"]) != sorted(ids):
        raise ValueError("Missing independent assessment of measured obligations")
    for item in matches[0]["obligations"]:
        if not item["reason"].strip():
            raise ValueError("Independent assessment needs a reason for " + item["id"])
        if not item["established"]:
            raise ValueError("Independent QA could not establish " + item["id"] + ". " + item["reason"])


def browser_failure_trials(receipt):
    """Include the measured mismatch from each independent reproduction."""
    trials = []
    for ref in receipt["native_refs"]:
        if reference(ref["path"]) != ref:
            raise ValueError("Changed browser failure evidence")
        results = read_json(ref["path"])["results"]
        failures = [dict(index=i,assertion=r["assertion"],actual=str(r.get("actual"))[:500],
                         **({"active_element":r["active_element"]} if "active_element" in r else {}))
                    for i,r in enumerate(results) if r.get("passed") is False and "assertion" in r]
        if not failures:
            raise ValueError("Browser trial lacks measured contradiction")
        trials.append(failures)
    if len(trials) != 2 or trials[0] != trials[1]:
        raise ValueError("Browser failure did not repeat at the same action")
    return trials


def _check_schema(plan, receipt, desktop_failure, runtime):
    browser_failure = receipt["status"] == "failed" and receipt["method"] == "browser" and (
        "dynamic_browser" in receipt["assertion_request"])
    if plan["schema_version"] == 3 and (receipt["status"] == "passed" or desktop_failure or browser_failure):
        payload = dict(receipt)
        payload.pop("observation_id")
        decision = payload.pop("behavior_review", None)
        if not decision or not runtime.verify_evidence(decision) or reference(decision["path"]) != decision:
            raise ValueError("Missing or changed independent QA assessment")
        review = validate_message("qa_behavior_review", read_json(decision["path"]))
        ids = receipt.get("oracle_observation_ids", [])
        if desktop_failure:
            failure_screens(receipt)
            ids = ["confirmed-defect"]
        if browser_failure:
            browser_failure_trials(receipt)
            ids = ["confirmed-defect"]
        require_judgment(review, governance.digest(payload), ids)


def _check_browser_request(request, qa, scenario, rows, receipt):
    if "dynamic_browser" in request:
        qa._validate_dynamic_browser(scenario, rows)
        if not receipt["native_refs"]:
            raise ValueError("Missing browser evidence")
    elif (
        receipt["method"] not in ("local_command", "component")
        or not qa._allowed_local(rows[0], receipt["method"])
        or "actions" in scenario
        or not scenario["steps"]
        or len(receipt["worker_refs"]) != len(scenario["steps"])
        or len({r["path"] for r in receipt["worker_refs"]}) != len(scenario["steps"])
    ):
        raise ValueError("Missing independent local worker evidence")


def _verify_browser_trace(request, plan, receipt, rows):
    if "dynamic_browser" in request and plan.get("schema_version") == 3 and receipt["status"] == "passed":
        protected = next(p for p in plan["criteria"] if p["criterion_id"] == rows[0]["id"])
        if protected["independent_trace"]:
            browser_requests(receipt)


def _verify_command_logs(receipt, *, split=False, transition=False):
    """Match each stream and exit code to one fresh, drained invocation."""
    logs = {}
    for ref in receipt["worker_refs"]:
        result = read_json(ref["path"])["command_result"]
        if result["log"] in logs:
            raise ValueError("Repeated command log")
        logs[result["log"]] = result
    for action in receipt["actions"]:
        log = action["log_ref"]
        result = logs.pop(log["path"], {})
        if (result.get("initial_bytes") != 0 or result.get("final_bytes") != Path(log["path"]).stat().st_size
                or result.get("log_sha256") != log["sha256"]
                or result.get("exit_code") != action["exit_code"]):
            raise ValueError("Unbound command output transition")
        if transition and not result["final_bytes"] and not (
                action["exit_code"] and action.get("stderr_ref") and action.get("stderr_bytes", 0) > 0):
            raise ValueError("Missing measured command output")
        if split or action.get("stderr_ref"):
            error = action.get("stderr_ref")
            if (not error or error not in receipt["evidence_refs"] or error["path"] == log["path"]
                    or result.get("stderr") != error
                    or action.get("stderr_bytes") != Path(error["path"]).stat().st_size):
                raise ValueError("Unbound command streams")
    if logs:
        raise ValueError("Unmatched command worker")


def verify_plan(receipt, contract, runtime):
    """Recheck measured requests and applicable QA decisions outside the original assignment."""
    from supervisor import functional_qa as qa, project_contract as cc
    ref = contract["project"].get("assurance", {}).get("oracle_ref")
    if not ref:
        return
    if reference(ref["path"]) != ref:
        raise ValueError("Approved observation plan changed")
    plan = read_json(ref["path"])
    if plan.get("schema_version") not in (2, 3):
        return
    from supervisor.intake_assurance import scope_digest
    qa.validate_intake_oracle(contract, scope_digest(contract), plan)
    keys = receipt["criterion_keys"]
    rows = [r for r in cc.required_criteria(contract) if {"criterion_id": r["id"],
            "target_key": r["target_key"], "definition_sha256": governance.digest(r)} in keys]
    if (len(rows) != 1 or len(keys) != 1 or receipt["contract_sha256"] != cc.contract_sha256(contract)
            or receipt.get("oracle_sha256") != ref["sha256"]):
        raise ValueError("Protected evidence binding changed")
    desktop_failure = receipt["status"] == "failed" and "dynamic_desktop" in receipt["assertion_request"]
    _check_schema(plan, receipt, desktop_failure, runtime)
    assignment = {"criteria": rows, "test_scope": {"oracle_ref": ref}}
    request = receipt["assertion_request"]
    behavior = next(p for p in plan["criteria"] if p["criterion_id"] == rows[0]["id"])
    if behavior.get("direct_exit"):
        from supervisor.desktop_tools import require_direct_exit
        require_direct_exit(request.get("dynamic_desktop", {}).get("steps", []))
    if "dynamic_desktop" in request:
        from supervisor.final_qa import desktop_context
        _, check = desktop_context(receipt, request["dynamic_desktop"], runtime.config, rows)
        if receipt["status"] == "passed":
            from supervisor.native_selection import account_switches
            switches = sum(s["verb"] == "click" and s["label"] == "point:1:120"
                           for s in request["dynamic_desktop"]["steps"])
            if switches < account_switches(rows[0]["expected"]):
                raise ValueError("Missing approved account transition")
            screens(receipt, behavior)
        binding = qa.approved_oracle_selection(assignment,check,rows)
        if binding.get("oracle_observation_ids") != request["dynamic_desktop"]["oracle_observation_ids"]:
            raise ValueError("Desktop obligations changed")
    elif "approved_check_id" in request:
        check = qa._approved_catalogue(runtime.config).get(request["approved_check_id"])
        if not check or not receipt["native_refs"] or rows[0]["id"] not in check["requirements"]:
            raise ValueError("Missing exact native measurement")
        binding = qa.approved_oracle_selection(assignment, check, rows)
    else:
        scenario = request.get("dynamic_browser") or request["scenario"]
        if scenario["method"] != receipt["method"] or qa._keys(scenario["criterion_keys"]) != qa._keys(keys):
            raise ValueError("Measured scenario differs from approved target")
        _check_browser_request(request, qa, scenario, rows, receipt)
        _verify_browser_trace(request, plan, receipt, rows)
        if (receipt["status"] == "passed" and qa._command_transition(scenario)
                and behavior.get("requires_change")):
            _verify_command_logs(receipt, transition=True)
        binding = qa.oracle_selection(assignment, scenario)
    if any(receipt.get(k) != v for k, v in binding.items()):
        raise ValueError("Missing or changed protected observations")


def _verify_measurement(receipt, runtime):
    from supervisor import functional_qa
    environment = read_json(receipt["environment_ref"]["path"])
    if environment["configuration_sha256"] != receipt["configuration_sha256"] or environment["method"] != receipt["method"]:
        raise ValueError("Observation environment differs")
    if receipt["candidate"]["manifest_sha256"] != receipt["candidate_manifest_sha256"]:
        raise ValueError("Observation candidate manifest differs")
    # Native and protected checks retain their exact operator definition and
    # independently verifiable underlying receipts.
    request = receipt["assertion_request"]
    if "approved_check_id" in request:
        _verify_approved(receipt, runtime, environment)
        return
    if "dynamic_browser" in request or "dynamic_desktop" in request:
        _verify_dynamic_browser(receipt, runtime, environment)
        return
    scenario = request["scenario"]
    if "python_identity" in environment:
        from supervisor import qa_python
        if environment["python_identity"] != qa_python.identity():
            raise ValueError("Built-in Python observer changed")
    if governance.digest(scenario) != receipt["assertion_sha256"] or scenario["method"] != receipt["method"]:
        raise ValueError("Observation assertion definition changed")
    actions = receipt["actions"]
    measurements = request["measurements"]
    if environment.get("split_streams"):
        _verify_command_logs(receipt, split=True)
    elif (any("stderr_ref" in action or "stderr_bytes" in action for action in actions)
          or any(a["source"] == "stderr" for a in scenario["assertions"])):
        raise ValueError("Combined command output cannot establish stderr")
    if [step["id"] for step in scenario["steps"]] != [action["id"] for action in actions]:
        raise ValueError("Observation action order differs")
    criterion_keys = {(row["criterion_id"], row["target_key"]) for row in receipt["criterion_keys"]}
    statuses, outputs = [], {}

    def verify_assertion_source():
        if source == "exit_code":
            actual = action["exit_code"]
        elif source == "stdout":
            actual = log_ref["sha256"] if hash_assertion else output
        elif source == "stderr":
            error = action["stderr_ref"]
            actual = error["sha256"] if hash_assertion else Path(error["path"]).read_text(
                encoding="utf-8", errors="replace")
        else:
            ref = measurement["value_ref"]
            if ref not in receipt["evidence_refs"]:
                raise ValueError("Unbound measured observation output")
            actual = (
                ref["sha256"]
                if hash_assertion
                else Path(ref["path"]).read_text(encoding="utf-8", errors="replace")
            )
        expected = functional_qa._resolve_output_reference(assertion["expected"], outputs)
        passed = functional_qa._assert_value(actual, assertion["operator"], expected)
        if (
            actual != measurement["actual"]
            or expected != measurement.get("expected", assertion["expected"])
            or passed is not measurement["passed"]
        ):
            raise ValueError("Recomputed assertion differs")
        if criterion_keys & functional_qa._keys(assertion["criterion_keys"]):
            statuses.append(passed)

    for step, action in zip(scenario["steps"], actions):
        resolved = functional_qa._resolve_step(step, outputs)
        if (resolved["argv"][1:] != action["argv"][1:] or resolved["cwd"] != action["cwd"]):
            raise ValueError("Measured command differs from resolved literal request")
        log_ref = action["log_ref"]
        if log_ref not in receipt["evidence_refs"]:
            raise ValueError("Unbound measured observation log")
        output = Path(log_ref["path"]).read_text(encoding="utf-8", errors="replace")
        if functional_qa._access_denied_without_output(action["exit_code"], output):
            raise ValueError("Windows execution access denial without product output is an infrastructure block, not a measured verdict")
        for assertion in scenario["assertions"]:
            if assertion["step_id"] != step["id"]:
                continue
            measurement = measurements[assertion["id"]]
            source = assertion["source"]
            hash_assertion = assertion["operator"] == "matches_sha256"
            verify_assertion_source()
        outputs[step["id"]] = output
    if not statuses or receipt["status"] != ("passed" if all(statuses) else "failed"):
        raise ValueError("Observation verdict differs from recomputed assertions")


def _verify_approved(receipt, runtime, environment):
    from supervisor.functional_qa import _approved_catalogue
    request = receipt["assertion_request"]
    if governance.digest(request) != receipt["assertion_sha256"]:
        raise ValueError("Approved observation request changed")
    check = _approved_catalogue(runtime.config).get(request["approved_check_id"])
    if not check or governance.digest(check["definition"]) != request["definition_sha256"]:
        raise ValueError("Approved check definition changed")
    definition = check["definition"]
    report = request["diagnostic"]
    if receipt["method"] != check["method"] or environment["platform"] != check["platform"]:
        raise ValueError("Approved check target differs")
    if check["id"].startswith("protected:"):
        from supervisor import project_runner
        project_runner.verified_read_roots(runtime.config)
        if report["expected_tests"] != definition["expected_tests"] or report["count"] != len(definition["expected_tests"]):
            raise ValueError("Protected test floor changed")
        if receipt["status"] == "passed" and (
            not report["passed"] or report["identities"] != definition["expected_tests"] or not receipt["worker_refs"]
        ):
            raise ValueError("Protected test identities did not pass")
        if receipt["status"] == "failed" and not report["failed_identities"]:
            raise ValueError("Protected failure lacks measured identities")
        return
    _verify_native_report(receipt, runtime.config, check, report, environment)


def _verify_dynamic_browser(receipt, runtime, environment):
    from supervisor.functional_qa import _dynamic_static_context
    from supervisor.project_contract import required_criteria, contract_sha256
    request = receipt["assertion_request"]
    if governance.digest(request) != receipt["assertion_sha256"]:
        raise ValueError("Dynamic browser observation request changed")
    contract = getattr(runtime, "contract", None)
    if contract is None:
        contract = read_json(runtime.config["contract"]["path"])
    if contract_sha256(contract) != receipt["contract_sha256"]:
        raise ValueError("Dynamic browser contract binding changed")
    keys = {(key["criterion_id"], key["target_key"]): key["definition_sha256"]
            for key in receipt["criterion_keys"]}
    rows = [row for row in required_criteria(contract) if (row["id"], row["target_key"]) in keys]
    if len(rows) != 1 or governance.digest(rows[0]) != keys[(rows[0]["id"], rows[0]["target_key"])]:
        raise ValueError("Dynamic browser criterion binding changed")
    if "dynamic_desktop" in request:
        from supervisor.final_qa import desktop_context
        # Only advisory measurements belong to a sprint. Both paths replay the
        # same desktop definition, actions, environment and native receipts.
        in_sprint = receipt["sprint_id"] is not None
        if (contract["project"].get("qa_policy") not in ("verification_required", "final_with_disclosed_gaps")
                or in_sprint != receipt.get("feedback_only", False)):
            raise ValueError("Desktop observation outside its authorized scope")
        config, check = desktop_context(receipt,request["dynamic_desktop"],runtime.config,rows)
        if check.get("inspect_entry"):
            from supervisor.final_qa import component_inputs
            if request.get("component_sources") != component_inputs(receipt["candidate"], check["inspect_entry"]):
                raise ValueError("Component source binding changed")
        if (request["definition_sha256"] != governance.digest(check["definition"])
                or receipt["method"] != "native" or environment["platform"] != check["platform"]
                or receipt["actions"] != check["definition"]["guest_job"]["visual_actions"]):
            raise ValueError("Desktop test changed")
        return _verify_native_report(receipt, config, check, request["diagnostic"], environment)
    scenario = request["dynamic_browser"]
    requested_keys = {(key["criterion_id"], key["target_key"]) for key in scenario["criterion_keys"]}
    if requested_keys != set(keys):
        raise ValueError("Dynamic browser requested targets changed")
    config, check = _dynamic_static_context(receipt, scenario, runtime.config, rows)
    if (request["definition_sha256"] != governance.digest(check["definition"])
            or receipt["method"] != check["method"] or environment["platform"] != "web"
            or receipt["actions"] != check["definition"]["actions"]):
        raise ValueError("Derived static browser observation changed")
    _verify_native_report(receipt, config, check, request["diagnostic"], environment)


def _verify_native_report(receipt, config, check, report, environment):
    definition = check["definition"]
    from native_qa import integration
    root = Path(config["state_dir"])
    native = integration.policy(config)
    candidate = {key: receipt["candidate"][key] for key in ("source_id", "tree_id", "candidate_id")}
    manager = integration.manager(root, native, readonly=True)
    if "recovery" in definition:
        from native_qa import recovery_bridge
        provider = integration.environment(native, definition, candidate, root)
        valid = receipt["status"] == "passed" and recovery_bridge.verify(config, native, root, candidate,
            definition, provider, report, integration.test_identity(native, definition), integration.check_plan(definition))
    else:
        provider = manager.evidence_config(report["evidence"])
        evidence_ids = report.get("reproduction") if receipt["status"] == "failed" else [report["evidence"]]
        if not evidence_ids or receipt["native_refs"] != [reference(manager.root / (item + ".json")) for item in evidence_ids]:
            raise ValueError("Native receipt references do not bind the measured provider records")
        if receipt["status"] == "failed":
            valid = integration.matches_failure(config, root, candidate, definition["id"], report.get("reproduction"), provider)
        else:
            valid = manager.verify(report["evidence"], project=native["project"], platform=definition["platform"],
                candidate=candidate, config=provider, test_id=integration.test_identity(native, definition),
                actions=integration.check_plan(definition))
    if not valid or governance.digest(provider) != environment["provider_sha256"]:
        raise ValueError("Native evidence or environment failed revalidation")


def _resolve_evidence_rows(receipt, assignment, check):
    keys = {(key["criterion_id"], key["target_key"]) for key in receipt["criterion_keys"]}
    rows = [row for row in assignment["criteria"] if (row["id"], row["target_key"]) in keys]
    if not check or set(check["requirements"]) != {row["id"] for row in rows}:
        raise ValueError("Protected native check binding changed")
    return rows


def _verify_approved_target(check, _approved_target, criterion):
    if not check or not _approved_target(criterion, check) or criterion["id"] not in check["requirements"]:
        raise ValueError("Approved evidence target mismatch")


def admit(assignment, ref, runtime):
    if assignment.get("test_scope", {}).get("feedback"):
        receipt = _measured_receipt(ref, runtime)
        if (not receipt.get("feedback_only") or assignment["purpose"] != "sprint"
                or runtime.binding["purpose"] != "sprint" or assignment["test_scope"].get("oracle_ref")
                or not assignment["sprint_id"] or assignment["sprint_id"] != runtime.binding["sprint_id"]
                or len(assignment["criteria"]) != 1):
            raise ValueError("Feedback observation outside its staged assignment")
    else:
        receipt = verify_receipt(ref, runtime)
    for key in ("assignment_id", "project_id", "contract_sha256", "sprint_id",
                "operation_id", "candidate_manifest_sha256"):
        if receipt[key] != assignment[key]:
            raise ValueError("Observation binding mismatch: " + key)
    expected = {(row["id"], row["target_key"]): governance.digest(row)
                for row in assignment["criteria"]}
    for key in receipt["criterion_keys"]:
        if expected.get((key["criterion_id"], key["target_key"])) != key["definition_sha256"]:
            raise ValueError("Observation criterion binding mismatch")
    from supervisor.functional_qa import _allowed_local, _approved_catalogue, _approved_target
    from supervisor.functional_qa import oracle_selection
    oracle_ref = assignment.get("test_scope", {}).get("oracle_ref")
    if oracle_ref:
        contract = getattr(runtime, "contract", None)
        if not contract or contract["project"].get("assurance", {}).get("oracle_ref") != oracle_ref:
            raise ValueError("Missing approved contract for protected evidence")
        if read_json(oracle_ref["path"]).get("schema_version") in (2, 3):
            # verify_receipt already replayed the exact plan, check and target.
            return receipt
        request = receipt["assertion_request"]
        scenario = request.get("scenario") or request.get("dynamic_browser")
        if scenario:
            binding = oracle_selection(assignment, scenario)
        elif request.get("approved_check_id"):
            from supervisor.functional_qa import approved_oracle_selection
            check = _approved_catalogue(runtime.config).get(request["approved_check_id"])
            rows = _resolve_evidence_rows(receipt, assignment, check)
            binding = approved_oracle_selection(assignment, check, rows)
        else:
            raise ValueError("Protected oracle lacks effect-bound observation")
        if any(receipt.get(key) != value for key, value in binding.items()):
            raise ValueError("Observation protected oracle binding mismatch")
    for criterion in assignment["criteria"]:
        if (criterion["id"], criterion["target_key"]) not in {
            (row["criterion_id"], row["target_key"]) for row in receipt["criterion_keys"]
        }:
            continue
        approved = receipt["assertion_request"].get("approved_check_id")
        if approved:
            check = _approved_catalogue(runtime.config).get(approved)
            _verify_approved_target(check, _approved_target, criterion)
        elif receipt["assertion_request"].get("dynamic_desktop"):
            if receipt["method"] != "native" or not receipt["native_refs"]:
                raise ValueError("Missing desktop evidence")
        elif receipt["assertion_request"].get("dynamic_browser"):
            from supervisor.functional_qa import _validate_dynamic_browser
            _validate_dynamic_browser(receipt["assertion_request"]["dynamic_browser"], [criterion])
        elif not _allowed_local(criterion, receipt["method"]):
            raise ValueError("Local evidence does not satisfy criterion target")
    return receipt


def compatibility(receipt, criterion, candidate, *, configuration_sha256=None, oracle_sha256=None,
                  oracle_observation_ids=None):
    """Whole-candidate default; absent verified dependency closure never narrows scope."""
    key = {"criterion_id": criterion["id"], "target_key": criterion["target_key"],
           "definition_sha256": governance.digest(criterion)}
    return (not receipt.get("feedback_only") and receipt["status"] == "passed" and receipt["boundary_released"]
            and receipt["candidate_manifest_sha256"] == candidate["manifest_sha256"]
            and configuration_sha256 is not None
            and receipt["configuration_sha256"] == configuration_sha256
            and (oracle_sha256 is None or receipt.get("oracle_sha256") == oracle_sha256)
            and (oracle_observation_ids is None or set(oracle_observation_ids) <=
                 set(receipt.get("oracle_observation_ids", [])))
            and key in receipt["criterion_keys"])
