"""Final-only testing. A guest script has no access to host code or verdicts."""
import time
import subprocess
from contextlib import nullcontext, ExitStack
from pathlib import Path
from supervisor import department_prompts
from supervisor.desktop_tools import (
    AmbiguousSelector, DesktopTools, catalogue as desktop_catalogue, compile_steps, fresh_desktop, normalize_step,
)
from supervisor.observation_evidence import screens as screens
from supervisor import functional_qa as qa, governance, qa_activity, project_contract as cc


def _discover_packages(platforms, regs, artifacts, builds):
    for key, extension in (("linux", "AppImage"), ("windows", "msi")):
        if key not in platforms or key not in regs:
            continue
        packages = [a for a in artifacts if a.lower().endswith("." + extension.lower())]
        if len(packages) != 1:
            continue
        package = packages[0]
        app = {"extension": extension, "executable": Path(package).name}
        if key == "windows":
            app.update(executable=Path(package).stem + ".exe", install_args=[])
        builds[key] = {
            "provider": "delivered_package",
            "output": package,
            "deployment": {
                "kind": key,
                "config": {"vm": regs[key]["vm"], "template": "base", "app": "candidate", "node_app": app},
            },
        }


def _needs_windows_source(platforms, builds, regs, contract, artifacts):
    return (
        "windows" in platforms
        and "windows" not in builds
        and "windows" in regs
        and regs["windows"].get("verified")
        and regs["windows"].get("managed_node")
        and regs["windows"]["vm"].get("backend") in ("qemu","sandbox")
        and contract["authority"].get("local_execution") is True
        and not artifacts
    )


def discover(cfg):
    """Resolve the service selection for new approvals only. Never replace an explicit policy."""
    from supervisor.native_selection import selection_path

    def select_windows_source(windows_source, saved, snapshot_for, builds, regs):
        entries = {
            windows_source.entrypoint(candidate["delivery"].get("entrypoint", ""))
            for sprint in saved["sprints"].values()
            for candidate in [sprint.get("retained_candidate")]
            if candidate
            and candidate.get("delivery")
            and all(
                candidate["identity"][k] == saved["checkpoint"][k]
                for k in ("manifest_sha256", "tree_id", "candidate_id", "source_id")
            )
        }
        if len(entries) == 1 and None not in entries:
            entry = entries.pop()
            try:
                windows_source.sources(entry, snapshot_for(saved["checkpoint"])["files"])
                builds["windows"] = windows_source.recipe(entry, regs["windows"]["vm"])
            except (ValueError, OSError, KeyError) as exc:
                cfg["_windows_source_gap"] = str(exc)

    try:
        receipt = Path(cfg["approval"]["path"])
        intake = receipt.parent
        if intake.parent.name != "intakes" or intake.parent.parent.name != "agency":
            return
        contract = cc.read_json(cfg["contract"]["path"])
        if not contract["project"].get("qa_policy") or cfg.get("native_qa"):
            return
        selection = selection_path(intake.parents[2])
        if not selection.exists():
            return
        root = Path(cc.read_json(selection)["root"]).resolve(strict=True)
        for other in (Path(cfg["source_root"]).resolve(), Path(cfg["state_dir"]).resolve()):
            if root.is_relative_to(other) or other.is_relative_to(root):
                return
        from native_qa.setup import registered_capabilities
        from native_qa import sandbox_setup
        regs = registered_capabilities(root)
        if sandbox_setup.preference(root)=="sandbox":
            sandbox = sandbox_setup.registration(root)
            if sandbox:
                regs["windows"] = sandbox
        cfg["_qa_platforms"] = sorted(regs)
        platforms = {r["target"]["platform"] for r in cc.required_criteria(contract)}
        builds = {}
        if "static_web" in regs and platforms.intersection({"web","any"}):
            builds["web"] = {"provider":"static_web", "deployment":{
                "kind":"static_web", "runtime":regs["static_web"]["runtime"]}}
        state = Path(cfg["state_dir"])/"state.json"
        if state.exists():
            saved = cc.read_json(state)
            manifest = saved["checkpoint"]["manifest_sha256"]
            artifacts = {a["path"] for s in saved["sprints"].values()
                         for candidate in [s.get("retained_candidate")]
                         if candidate and candidate["identity"]["manifest_sha256"] == manifest
                         for a in candidate["delivery"].get("artifacts", [])}
            _discover_packages(platforms, regs, artifacts, builds)
            if (_needs_windows_source(platforms, builds, regs, contract, artifacts)):
                from native_qa import windows_source
                from supervisor.sprint_runtime import snapshot_for
                select_windows_source(windows_source, saved, snapshot_for, builds, regs)
        if builds:
            cfg["native_qa"] = {"project":"p-"+cfg["project_id"],"install_root":str(root),
                                 "builds":builds,"checks":[]}
    except (ValueError, KeyError, OSError, TypeError):
        return


def desktop_context(assignment, scenario, config, rows):
    from native_qa import integration
    row, = rows
    platform = row["target"]["platform"]
    native = integration.policy(config)
    if (platform not in ("windows","linux") or "native" not in qa._oracle_methods(row)
            or scenario["method"] != "native" or scenario["timeout_seconds"] != 120
            or qa._keys(scenario["criterion_keys"]) != {qa._target_key(row)}
            or set(scenario) != {"method","criterion_keys","timeout_seconds","steps","oracle_observation_ids"}):
        raise ValueError("Invalid desktop test binding")
    if any(row["id"] in check["requirements"] for check in native["checks"]):
        raise ValueError("Do not replace registered observations")
    job = compile_steps(scenario["steps"])
    name = "desktop-"+governance.digest([assignment["assignment_id"],assignment["candidate_manifest_sha256"],scenario])[:32]
    definition = dict(id=name,platform=platform,requirements=[row["id"]],paths=["*"],guest_job=job,ttl=600)
    scoped = dict(native,checks=[definition],builds={platform:native["builds"][platform]},
                  required_platforms={},guest_acceptance={})
    effective = dict(config,native_qa=scoped)
    integration.policy(effective)
    integration.check_capability(scoped, definition)
    return effective, dict(id=name,method="native",platform=platform,requirements=[row["id"]],definition=definition)


def source_preview(assignment, runtime, row, prepared=None):
    """Observe once per assignment for planning. Never use this as a verdict."""
    from native_qa import host_visual
    if not hasattr(runtime, "_source_preview"):
        if not prepared:
            qa_activity.note(runtime, "launch")
        with (nullcontext(prepared) if prepared else fresh_desktop(assignment, runtime, row)) as (manager, lease, state):
            time.sleep(3)
            screen = host_visual.observe(state, 20)
            live = manager.lease(lease)
            if runtime.should_stop() or live["cancelled"] or live["expires"] <= time.time():
                raise TimeoutError("Windows source inspection interrupted")
        preview = dict(candidate=assignment["candidate_manifest_sha256"],
                       screenshot_sha256=screen["screenshot_sha256"], visible_text=screen["text"][:5000])
        governance.atomic(runtime.cycle/"evidence"/"source-preview.json", preview)
        runtime._source_preview = preview
        qa_activity.note(runtime, "screen")
    if runtime._source_preview["candidate"] != assignment["candidate_manifest_sha256"]:
        raise ValueError("Windows source preview is for a different candidate")
    return runtime._source_preview["visible_text"]


def manual(assignment, runtime, row, scenario, error, prepared=None):
    """Walk a fresh disposable desktop one visible action at a time. Replay on a clean lease."""
    with (nullcontext(prepared) if prepared else fresh_desktop(assignment, runtime, row)) as owned, \
            DesktopTools(owned,row["target"]["platform"],runtime.should_stop,
                         guest_tools=runtime.config["native_qa"]["builds"][row["target"]["platform"]].get("provider") == "windows_python_source") as tools:
        steps, trail = [], []
        build = runtime.config["native_qa"]["builds"][row["target"]["platform"]]
        available = desktop_catalogue(build,row["target"]["platform"])
        available["guest_ui"] = tools.discover()
        if available["guest_ui"].get("status")=="available" and "close" in available["guest_ui"].get("diagnostics",[]):
            available["controls"]["close"]="Request normal application close. Leave label and value empty. Verify exit, then click Relaunch if needed."
        governance.atomic(runtime.cycle/"evidence"/("guest-ui-"+governance.digest(row)[:16]+".json"),
                          available["guest_ui"])
        for _ in range(available["max_steps"]):
            typed = steps[-1]["value"] if steps and steps[-1]["verb"]=="type" else None
            screen = tools.observe(typed,detail=True)
            packet = {"criterion":row,"tools":available,"script":scenario["steps"],"error":error,"actions":steps,
                      "prior_screens":trail[-6:],"visible_text":screen["text"][:5000]}
            move = runtime.invoke("qa","qa_walk",
                department_prompts.for_call(runtime, "qa_walk"),packet)
            tools.guard()
            if move.get("step",{}).get("verb") == "stop":
                raise ValueError(move["step"]["value"].strip()[:420] or "No safe next action")
            if move.get("replay"):
                return [normalize_step(item) for item in move["replay"]]
            if move["finished"]:
                return steps
            step = normalize_step(move["step"])
            if steps and steps[-1] == step:
                error = "Duplicate action declined. Review completed actions and the current screen."
                continue
            if step["verb"] == "expect":
                if step["value"] not in screen["text"]:
                    if steps:
                        return steps+[step]
                    raise ValueError("Initial expectation absent during manual observation")
            else:
                try:
                    tools.input(screen,step)
                except AmbiguousSelector:
                    raise
                except ValueError as exc:
                    error = str(exc)
                    continue
            error = ""
            trail.append(screen["text"][:1000])
            steps.append(step)
            governance.atomic(runtime.cycle/"evidence"/("walk-"+governance.digest(row)[:16]+".json"),
                              dict(actions=steps, last_screen=screen["screenshot_sha256"]))
        raise ValueError("Manual interaction budget exhausted")


def preserve_expectations(original, corrected):
    def assertions(steps):
        return [s["value"] for s in steps if s["verb"]=="expect"]
    expected = [v for v in assertions(original) if v.strip()]
    actual = assertions(corrected)
    if original and original[-1]["verb"] != "expect":
        # A truncated proposal can append its missing terminal observation.
        actual = actual[:len(expected)]
    if expected and expected != actual:
        raise ValueError("Interaction correction changed expected behavior")
    compile_steps(corrected)


def desktop(assignment, runtime, row, plan):
    with ExitStack() as stack:
        return _desktop(assignment, runtime, row, plan, stack)


def _desktop(assignment, runtime, row, plan, stack):
    packet, prepared = prepare_desktop(assignment, runtime, row, plan, stack)
    try:
        program = runtime.invoke("qa","qa_interaction",
            department_prompts.for_call(runtime, "qa_interaction"),packet)
    except (ValueError, RuntimeError) as exc:
        if runtime.should_stop() or not qa_activity.enabled(runtime.config):
            raise
        program = dict(requires_interaction=False, steps=[], coverage="explore",
                       reason="Interaction planner unavailable: "+str(exc)[:300])
    return run_program(assignment, runtime, row, plan, stack, prepared, program, interactive=True)


def prepare_desktop(assignment, runtime, row, plan, stack):
    """One verified environment and capability discovery for a compatible group."""
    from native_qa import readiness
    platform = row["target"]["platform"]
    from native_qa import sandbox_setup, integration
    if sandbox_setup.selected(runtime.config["native_qa"]["builds"].get(platform,{})):
        integration.check_capability(runtime.config["native_qa"],{"platform":platform})
    else:
        readiness.verify(Path(runtime.config["native_qa"]["install_root"]),platform)
    prepared = None
    packet = {"criterion":row,"behavior":plan,"delivery":assignment["delivery"]}
    build = runtime.config["native_qa"].get("builds", {}).get(platform, {})
    if build.get("provider") == "windows_python_source":
        if not hasattr(runtime, "_source_preview"):
            qa_activity.note(runtime,"launch",[row])
            prepared = stack.enter_context(fresh_desktop(assignment, runtime, row))
        packet["interface_sources"] = [n for n in getattr(runtime,"files",{}) if n.endswith(".py") and "test" not in n][:60]
        packet["untrusted_initial_screen"] = source_preview(assignment, runtime, row, prepared)
    packet["tools"] = desktop_catalogue(build,row["target"]["platform"])
    if prepared:
        with DesktopTools(prepared,platform,runtime.should_stop,guest_tools=True) as tools:
            discovery=tools.discover()
            if build.get("kit") and not sandbox_setup.selected(build):
                inventory = tools.kit_inventory()
                governance.atomic(runtime.cycle/"evidence"/"guest-kit.json", inventory)
                discovery["tool_diagnostics"] = inventory["checks"]
            runtime._desktop_catalogue = packet["tools"]
            packet["tools"]["guest_ui"] = discovery
            if discovery.get("status")=="available" and "close" in discovery.get("diagnostics",[]):
                packet["tools"]["controls"]["close"]="Request normal application close. Leave label and value empty. Verify exit, then click Relaunch if needed."
            governance.atomic(runtime.cycle/"evidence"/("guest-ui-"+governance.digest(row)[:16]+".json"),discovery)
    elif build.get("provider") == "windows_python_source" and hasattr(runtime, "_desktop_catalogue"):
        packet["tools"] = runtime._desktop_catalogue
    return packet, prepared


def _noninteractive_coverage(coverage, assisted):
    return coverage == "noninteractive" or (coverage == "unsupported" and not assisted)


def _needs_assistance(coverage, original, program):
    return coverage in ("unsupported", "explore") or not original or not program["requires_interaction"]


def run_program(assignment, runtime, row, plan, stack, prepared, program, *, interactive=False):
    coverage = program.get("coverage","complete" if program["requires_interaction"] else
                           "explore" if plan.get("required_observations") else "unsupported")
    reason = program.get("reason", "Planner declined without a recorded reason")
    assisted = qa_activity.enabled(runtime.config)
    if _noninteractive_coverage(coverage, assisted):
        return unavailable(row, reason)
    scenario = dict(method="native",criterion_keys=[dict(criterion_id=row["id"],target_key=row["target_key"])],
                    steps=[normalize_step(step) for step in program["steps"]],timeout_seconds=120,
                    oracle_observation_ids=sorted(o["id"] for o in plan.get("required_observations",[])))
    folder = runtime.cycle/"evidence"/("interaction-"+governance.digest(row)[:16])
    original = scenario["steps"]
    error = reason
    fallback = "assisted" if assisted else "manual"
    phases = ("script",fallback) if original and program["requires_interaction"] else (fallback,)
    if not interactive and not assisted:
        if _needs_assistance(coverage, original, program):
            return unavailable(row, reason)
        phases = ("script",)

    def prepare_script():
        nonlocal prepared
        if phase != "script" and original:
            preserve_expectations(original, scenario["steps"])
        _, check = desktop_context(assignment, scenario, runtime.config, [row])
        qa.approved_oracle_selection(assignment, check, [row])
        governance.atomic(folder / (phase + ".json"), scenario)
        owned, prepared = prepared, None
        (measured,) = qa._run_native(
            assignment,
            None,
            runtime,
            [row],
            dynamic_scenario=scenario,
            **({"prepared": owned} if owned else {}),
        )
        if measured["status"] == "blocked":
            raise ValueError(measured["observed"])
        if phase == "assisted":
            qa_activity.note(runtime, "assisted_stop", [row], detail="Replay result: " + measured["status"])
        if coverage == "partial":
            governance.atomic(folder / "partial.json", measured)
            summary = "Partial desktop observation only. " + reason
            if measured["status"] == "passed":
                summary += " Observed on replay: " + ", ".join(
                    s["value"] for s in scenario["steps"] if s["verb"] == "expect"
                )
            else:
                summary += " The subset did not complete successfully."
            return unavailable(row, summary)
        return measured

    for phase in phases:
        if runtime.should_stop():
            raise TimeoutError("QA time budget exhausted")
        try:
            qa_activity.note(runtime, phase, [row])
            if phase == "assisted":
                from supervisor import assisted_qa
                qa_activity.note(runtime,"assisted_trigger",[row],detail=error)
                if not prepared:
                    prepared = stack.enter_context(fresh_desktop(assignment,runtime,row))
                    time.sleep(3)
                scenario["steps"] = assisted_qa.operate(assignment,runtime,row,original,error,prepared)
                stack.close()
                prepared = None
                qa_activity.note(runtime,"assisted_replay",[row])
            if phase == "manual":
                scenario["steps"] = manual(assignment,runtime,row,scenario,error,prepared)
                if prepared:
                    stack.close()
                prepared = None  # Always replay a walkthrough on a clean overlay.
            return prepare_script()
        except (ValueError,OSError,RuntimeError,KeyError,TimeoutError,subprocess.TimeoutExpired) as exc:
            if phase == "script" and not prepared:
                stack.close()
            if str(exc).startswith(("Native failure", "Native pass receipt", "Native receipt lacks")):
                return qa._blocked(row,str(exc))
            qa_activity.note(runtime, "error", [row])
            trigger = error
            error = str(exc)[:500] or "Desktop interaction failed"
            if phase == "assisted":
                qa_activity.note(runtime,"assisted_stop",[row],detail=error)
                error = trigger[:320]+". Assisted QA: "+error
            governance.atomic(folder/(phase+"-error.json"),dict(error=error))
    return unavailable(row,(reason+" | " if coverage=="partial" else "")+error)


def unavailable(row, reason):
    return qa._blocked(row,"Testing unavailable: "+reason[:800],prerequisite="QA capability unavailable")

def _desktop_target(platform, builds, row, plan, catalogue):
    return (
        platform in ("windows", "linux")
        and platform in builds
        and "native" in qa._oracle_methods(row)
        and not plan.get("independent_trace")
        and not any(row["id"] in c["requirements"] for c in catalogue.values())
    )


def execute(assignment, runtime):
    """Only observer limitations are deliverable. Invalid evidence still fails admission."""
    from native_qa import integration
    policy = integration.policy(runtime.config) or {}
    builds = policy.get("builds",{})
    plans = {}
    ref = assignment["test_scope"].get("oracle_ref")
    if ref:
        if qa.evidence.reference(ref["path"]) != ref:
            raise ValueError("Protected QA plan changed")
        plans = {p["criterion_id"]:p for p in cc.read_json(ref["path"])["criteria"]}
    qa_activity.note(runtime, "discover")
    catalogue = qa._approved_catalogue(runtime.config)
    eligible, missing = qa._available(assignment,runtime,catalogue,plans,builds.get("web"))
    results = {}
    desktop_rows = []

    def missing_reason():
        reason = missing[key]["observed"]
        if plan.get("independent_trace") or row["target"].get("capability") == "component":
            needs = [item["description"] for item in plan.get("required_observations", [])]
            gap = dict(
                criterion=row["id"],
                target=row["target_key"],
                reason=reason,
                required_observations=plan.get("required_observations", []),
            )
            governance.atomic(
                runtime.cycle / "evidence" / ("missing-" + governance.digest(row)[:16] + ".json"), gap
            )
            if needs:
                reason += ". Requires " + " ".join(needs)
        if platform == "windows" and runtime.config.get("_windows_source_gap"):
            reason += " Windows source staging: " + runtime.config["_windows_source_gap"]
        results[key] = unavailable(row, reason)
        return reason

    for row in assignment["criteria"]:
        key = qa._target_key(row)
        if key not in missing:
            continue
        if runtime.operator_stop():
            raise RuntimeError("QA interrupted by operator")
        platform = row["target"]["platform"]
        plan = plans.get(row["id"],{})
        if (_desktop_target(platform, builds, row, plan, catalogue)):
            desktop_rows.append((row, plan))
            continue
        else:
            reason = missing_reason()
        qa_activity.note(runtime, "missing" if results[key]["status"] == "blocked" else "done", [row])
    if desktop_rows:
        from supervisor import qa_batch
        start_calls = getattr(runtime,'calls',0)
        results.update(qa_batch.execute(assignment, runtime, desktop_rows))
    if plans:
        qa._judge(assignment,runtime,results,plans)
    if desktop_rows:
        qa_batch.report(assignment, runtime, desktop_rows, results, start_calls)

    def record_ordinary_results(results):
        nonlocal reason
        for result in ordinary["results"]:
            if result["status"] == "blocked" and result["observed"].startswith(
                "Windows execution access denied"
            ):
                result = unavailable(result, result["observed"])
            if result["status"] == "blocked" and not result["blocker"].get("diagnostics"):
                reason = result["observed"]
                if reason.startswith(
                    (
                        "QA selection remains invalid",
                        "No independent observation",
                        "Native check blocked:",
                        "No configured independent observer",
                        "Independent event capture unavailable",
                    )
                ):
                    result = unavailable(result, reason)
            results[qa._target_key(result)] = result

    if eligible:
        subset = dict(assignment,criteria=eligible)
        from supervisor.sprint_runtime import ObserverUnavailable
        try:
            ordinary = qa.execute(subset,runtime)
        except ObserverUnavailable as exc:
            ordinary = {"results":[unavailable(row,str(exc)) for row in eligible]}
        record_ordinary_results(results)
    if policy:
        location = Path(runtime.config["state_dir"])/"native-qa"/"native.sqlite"
        if location.exists():
            manager = integration.manager(location.parent.parent,policy,readonly=True)
            if any(lease["project"] == policy["project"] for lease in manager.status()["leases"]):
                raise ValueError("QA resources still owned. Reconcile before delivery.")
    if runtime.operator_stop():
        raise RuntimeError("QA interrupted by operator")
    ordered = [results[qa._target_key(r)] for r in assignment["criteria"]]
    return qa.validate_result(assignment,dict(qa._header(assignment),status=qa._aggregate(ordered),
        results=ordered,summary="Final candidate assessment",context_updates=[]),runtime)
