"""Independent final testing. A guest script has no access to host code or verdicts."""
import time
import subprocess
import re
from contextlib import nullcontext, ExitStack
from pathlib import Path
from supervisor import department_prompts
from supervisor.desktop_tools import (
    AmbiguousSelector, DesktopTools, catalogue as desktop_catalogue, compile_steps, fresh_desktop, normalize_step,
)
from supervisor.observation_evidence import screens as screens
from supervisor import functional_qa as qa, governance, qa_activity, project_contract as cc


def _approved_profiles(cfg, contract):
    from supervisor.native_selection import enrolled_profiles, needs_profiles
    project = contract["project"]
    if (project.get("mode") != "new" or project.get("qa_policy") != "verification_required"
            or contract["authority"].get("local_execution") is not True):
        return None
    rows = cc.required_criteria(contract)
    if ({r["target"]["platform"] for r in rows} != {"windows"}
            or not any(r["target"]["capability"] == "native" and needs_profiles(r["expected"]) for r in rows)):
        return None
    fixture = enrolled_profiles()
    if not fixture:
        return None
    from hashlib import sha256
    approval = Path(cfg["approval"]["path"])
    raw = approval.read_bytes()
    import json
    receipt = cc.validate_message("approval_receipt", json.loads(raw))
    digest = cfg["contract"]["sha256"]
    if (sha256(raw).hexdigest() != cfg["approval"]["sha256"]
            or receipt["contract_sha256"] != digest or cc.contract_sha256(contract) != digest
            or sha256(Path(cfg["contract"]["path"]).read_bytes()).hexdigest() != digest
            or receipt["project_id"] != cfg["project_id"] or receipt["intake_id"] != approval.parent.name
            or Path(receipt["source_root"]).resolve() != Path(cfg["source_root"]).resolve()
            or Path(cfg["state_dir"]).resolve() != (approval.parent/"profile/state").resolve()):
        raise ValueError("Windows profile selection requires the current approved intake")
    return fixture


def profile_fixture(root, cfg, contract):
    """Use a matching explicit fixture or an enrolled child of this approved provider."""
    import json
    import os
    from native_qa import readiness, sandbox_setup
    raw = os.environ.get("SUPERVISOR_QA_PROFILE_FIXTURE")
    if raw:
        fixture = json.loads(raw)
        if (fixture["contract"] != cfg["contract"]["sha256"] or
                fixture["approval"] != cfg["approval"]["sha256"]):
            return root, None
    else:
        fixture = _approved_profiles(cfg, contract)
        if not fixture:
            return root, None
    child = Path(fixture["root"]).resolve(strict=True)
    if (child == root or child in root.parents or root in child.parents
            or {r["target"]["platform"] for r in cc.required_criteria(contract)} != {"windows"}
            or sandbox_setup.preference(root) == "sandbox" or sandbox_setup.preference(child) == "sandbox"):
        raise ValueError("Separate Windows QEMU profile fixture required")
    for key in ("source_root", "state_dir"):
        other = Path(cfg[key]).resolve()
        if other.is_relative_to(child) or child.is_relative_to(other):
            raise ValueError("Profile fixture overlaps a project")
    parent = readiness.verify(root, "windows")
    current = readiness.verify(child, "windows")
    a, b = parent["vm"], current["vm"]
    chain = b.get("backing_chain", [])
    if (parent["template"] != fixture["parent"] or current["template"] != fixture["template"]
            or a["backend"] != "qemu" or not chain or chain[1:] != a.get("backing_chain", [])
            or chain[0]["path"] != a["disk"] or chain[0]["sha256"] != a["sha256"]
            or not Path(b["disk"]).resolve(strict=True).is_relative_to(child)
            or b != dict(a, disk=b["disk"], sha256=b["sha256"], backing_chain=chain)):
        raise ValueError("Profile fixture does not extend the selected QEMU image")
    if not current.get("managed_node"):
        raise ValueError("Expected a managed Windows profile derivative")
    return child, b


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


def _windows_entry(value, contract):
    """Resolve a command or a declared source file. Never run delivery text."""
    from native_qa.windows_source import entrypoint
    if not isinstance(value, str):
        return None
    command = entrypoint(value)
    if command:
        return command
    path = value.replace("\\", "/").removeprefix("./")
    delivery = contract["project"].get("delivery") or {}
    if (contract["authority"].get("local_execution") is not True
            or not path.endswith(".py") or entrypoint("python " + path) != path
            or path not in delivery.get("targets", [])):
        return None
    return path
def discover(cfg):
    """Resolve the service selection for new approvals only. Never replace an explicit policy."""
    from supervisor.native_selection import selection_path

    def select_windows_source(windows_source, saved, snapshot_for, builds, regs):
        nonlocal root
        entries = {
            _windows_entry(candidate["delivery"].get("entrypoint", ""), contract)
            for sprint in saved["sprints"].values()
            for candidate in [sprint.get("retained_candidate")]
            if candidate
            and candidate.get("delivery")
            and all(
                candidate["identity"][k] == saved["checkpoint"][k]
                for k in ("manifest_sha256", "tree_id", "candidate_id", "source_id")
            )
        }
        if len(entries) != 1 or None in entries:
            cfg["_windows_source_gap"] = "Require one current Python launch command or approved .py delivery target"
            return
        entry = entries.pop()
        try:
            windows_source.sources(entry, snapshot_for(saved["checkpoint"])["files"])
            vm = regs["windows"]["vm"]
            if vm["backend"] == "qemu":
                selected, child_vm = profile_fixture(root, cfg, contract)
                if child_vm is not None:
                    paired = windows_source.recipe(entry, child_vm)
                    if not paired.get("profile_fixture"):
                        raise ValueError("Companion unavailable for the selected Windows image")
                    root, builds["windows"] = selected, paired
                    return
            builds["windows"] = windows_source.recipe(entry, vm)
        except (ValueError, OSError, KeyError) as exc:
            cfg["_windows_source_gap"] = str(exc)
    try:
        receipt = Path(cfg["approval"]["path"])
        intake = receipt.parent
        if intake.parent.name != "intakes" or intake.parent.parent.name != "agency":
            return
        contract = cc.read_json(cfg["contract"]["path"])
        if contract["project"].get("qa_policy") in (None, "disabled") or cfg.get("native_qa"):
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


def source_component(row, builds):
    """Windows source inspection combined with real application startup."""
    target = row["target"]
    expected = row.get("expected", "")
    build = builds.get("windows", {})
    if target.get("platform") != "windows" or build.get("provider") != "windows_python_source":
        return False
    from supervisor.native_selection import window_launch
    capability = target.get("capability")
    if capability == "cli":
        # Existing command targets require the actual deployed Python entry.
        from native_qa.windows_source import entrypoint
        commands = re.findall(r"\x60([^\x60\r\n]+)\x60", expected)
        entries = [entrypoint(cmd) for cmd in commands if re.match(r"(?i)^(?:python|py)\s+", cmd)]
        return bool(window_launch(expected) and build.get("entry") and entries == [build["entry"]])
    if capability in ("native", "desktop"):
        return bool(window_launch(expected) and re.search(
            r"\b(?:imports?|source|dependencies|standard[ -]library)\b", expected, re.I))
    return bool(capability == "component"
                and re.search(r"\b(?:inspect|review|examine|verify|check)\b", expected, re.I)
                and re.search(r"(?:\.py\b|\bimports?\b|\bsource\b)", expected, re.I)
                and re.search(r"\b(?:startup|launch\w*|window|desktop|gui|tkinter)\b", expected, re.I))


def component_inputs(candidate, entry):
    from native_qa.windows_source import sources
    from supervisor.observation_evidence import reference
    path = candidate["identity_file"]
    if reference(path)["sha256"] != candidate["manifest_sha256"]:
        raise ValueError("Source inspection candidate changed")
    files = cc.read_json(path)["files"]
    selected = {name:files[name] for name in sources(entry, files) if name.lower().endswith((".py", ".pyw"))}
    if not selected:
        raise ValueError("No deployed Python source to review")
    return selected


def inspection_text(runtime, files):
    from native_qa.windows_source import checked
    import hashlib
    remaining, result = 49152, {}
    for name, digest in files.items():
        path = checked(Path(runtime.stage).resolve(strict=True), name)
        with path.open("rb") as stream:
            raw = stream.read(remaining + 1)
        if len(raw) > remaining or hashlib.sha256(raw).hexdigest() != digest:
            raise ValueError("Source inspection exceeded its bound or candidate changed")
        remaining -= len(raw)
        result[name] = raw.decode("utf-8-sig")
    return result


def desktop_context(assignment, scenario, config, rows):
    from native_qa import integration
    row, = rows
    platform = row["target"]["platform"]
    native = integration.policy(config)
    inspection = source_component(row, native["builds"])
    if (platform not in ("windows","linux") or ("native" not in qa._oracle_methods(row) and not inspection)
            or scenario["method"] != "native" or scenario["timeout_seconds"] != 120
            or qa._keys(scenario["criterion_keys"]) != {qa._target_key(row)}
            or set(scenario)-{"local_text_file"} != {"method","criterion_keys","timeout_seconds","steps","oracle_observation_ids"}):
        raise ValueError("Invalid desktop test binding")
    if any(row["id"] in check["requirements"] for check in native["checks"]):
        raise ValueError("Do not replace registered observations")
    if "local_text_file" in scenario:
        from supervisor.desktop_tools import profile_key
        build=native["builds"][platform]
        if (platform!="windows" or build.get("provider")!="windows_python_source"
                or build["deployment"]["config"]["vm"].get("backend")!="qemu"):
            raise ValueError("Local profile measurements require Windows source QEMU")
        profile_key(scenario["local_text_file"])
    job = compile_steps(scenario["steps"])
    name = "desktop-"+governance.digest([assignment["assignment_id"],assignment["candidate_manifest_sha256"],scenario])[:32]
    definition = dict(id=name,platform=platform,requirements=[row["id"]],paths=["*"],guest_job=job,ttl=600)
    scoped = dict(native,checks=[definition],builds={platform:native["builds"][platform]},
                  required_platforms={},guest_acceptance={})
    effective = dict(config,native_qa=scoped)
    integration.policy(effective)
    integration.check_capability(scoped, definition)
    check = dict(id=name,method="native",platform=platform,requirements=[row["id"]],definition=definition)
    if inspection:
        check["inspect_entry"] = native["builds"][platform]["entry"]
    return effective, check


def source_preview(assignment, runtime, row, prepared=None):
    """Observe once per assignment for planning. Never use this as a verdict."""
    from native_qa import host_visual
    if not hasattr(runtime, "_source_preview"):
        if not prepared:
            qa_activity.note(runtime, "launch")
        with (nullcontext(prepared) if prepared else fresh_desktop(assignment, runtime, row)) as (manager, lease, state):
            time.sleep(3)
            if state.get("guest_tool_port") and "sandbox" not in state:
                with DesktopTools((manager, lease, state), "windows", runtime.should_stop, guest_tools=True) as tools:
                    ready = tools.wait_for_window()
                governance.atomic(runtime.cycle/"evidence"/"preview-readiness.json", {"owned_foreground": ready})
            screen = host_visual.observe(state, 20)
            live = manager.lease(lease)
            if runtime.should_stop() or live["cancelled"] or live["expires"] <= time.time():
                raise TimeoutError("Windows source inspection interrupted")
        if screen.get("screenshot_path"):
            from supervisor.desktop_readings import image_file
            runtime.initial_frame = image_file(screen)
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
    expected = assertions(original)
    actual = assertions(corrected)
    if expected and original[-1]["verb"] == "expect":
        if not actual or actual.pop() != expected.pop():
            raise ValueError("Interaction correction changed expected behavior")
    remaining = iter(actual)
    if any(value not in remaining for value in expected):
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
    from native_qa import integration, readiness, sandbox_setup
    platform = row["target"]["platform"]
    policy = runtime.config["native_qa"]
    build = policy.get("builds", {}).get(platform, {})
    if sandbox_setup.selected(build):
        integration.check_capability(policy, {"platform": platform})
    else:
        readiness.verify(Path(policy["install_root"]), platform)
    prepared = None
    packet = {"criterion":row,"behavior":plan,"delivery":assignment["delivery"]}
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
            if discovery.get("input_transport") == "serial_challenge_verified" and getattr(runtime, "initial_frame", None):
                packet["tools"]["controls"]["click"] += " Or point:X:Y in native image pixels from top left."
                packet["tools"]["controls"]["expect"] += " Use label readout for a single main display. On a multi-control form use readout:ROLE:N for exact isolated text, ROLE one of caption (field heading), button, editor (editable contents), display (noneditable output), message (feedback). N counts controls of that role from 1 top to bottom then left to right excluding window chrome. Every protected literal requires an exact readout. For requires_change measure distinct values at the SAME readout label across input. A clearly visible blank editor requires readout:editor:N with value the empty string. Always include a separate nonempty assertion. No blank OCR assertions. General OCR cannot establish exact literals."
                packet["tools"]["controls"]["launch"] = (
                    "Automatic initial launch. After normal exit wait 2 seconds then use click with label "
                    "point:1:1 on the fixed borderless Relaunch button at the screen origin and use a wait step before reading the newly opened window. "
                    "The launcher refuses that point while the candidate is running and checks button ownership "
                    "and foreground on exit. Do not use OCR for this launcher control.")
                if build.get("deployment",{}).get("config",{}).get("vm",{}).get("backend")=="qemu":
                    packet["tools"]["evidence"] = (
                        "Owned Windows foreground images and exact readouts. With local_text_file each "
                        "readout also collects per-user disk hashes, Windows account identity, the running "
                        "child process token and an outbound network isolation measurement. The restricted "
                        "source launcher records the runtime and entry point with no installer. "
                        "The internal network probe tests socket access denial under the same account. "
                        "Use no network command. Measurements are automatic, not assumed successful.")
                    if discovery.get("profile_switch"):
                        packet["tools"]["evidence"] += (
                            " Each user session additionally measures the running QEMU network restrictions, "
                            "Windows SID firewall scope, MSI event history and machine/user uninstall registrations.")
                    packet["tools"]["profile_evidence"]=(
                        "For per-user text storage supply local_text_file using the actual pinned source location "
                        "using Directory/file.txt for LOCALAPPDATA, or roaming:Directory/file.txt for APPDATA. "
                        "These are distinct locations. Include roaming: only for roaming AppData. One new application directory, "
                        "ASCII names, no traversal. The guest directly observes absence or SHA256 of up to 64KiB "
                        "of UTF8 text at every readout and after exit before launcher click. Supervisor matches raw "
                        "and LF-normalized text against exact readouts. This can verify stored text, unchanged storage "
                        "and absence without a shell. Use readout assertions at every required state. The guest also "
                        "measures user identity, token elevation, administrator membership and account isolation sink. "
                        "Use null when no file observation applies.")
                    if discovery.get("profile_switch"):
                        packet["tools"]["controls"]["key"] += (
                            " For a spaces-only "
                            "test follow the space keys with key focus ctrl+a then key focus ctrl+c "
                            "before the action. The space count and any trailing line ending are separately recorded.")
                        packet["tools"]["controls"]["click"] += (
                            " With profile evidence, use points from the initial image even after reopening. "
                            "Supervisor follows the window offset only if the dimensions match. "
                            "Launcher points remain absolute.")
                        packet["tools"]["controls"]["launch"] = (
                            "One Windows disk, two standard users. Initial launch as the first user. "
                            "After the current program exits click point:1:1 for the SAME user, or click "
                            "point:1:120 for the OTHER user. Include the full sequence and at least one round trip for "
                            "a two-user check. These launcher clicks automatically wait for verified exit "
                            "and the new foreground when local_text_file is selected. No wait verbs needed. "
                            "Each session needs its own exact readout. Never target a launcher while live.")
                        packet["tools"]["profile_evidence"] += (
                            " For space-only input with local_text_file, prove actual contents before the "
                            "action by key focus ctrl+a immediately followed by key focus ctrl+c. This "
                            "measures the selected space count directly from the current process in the "
                            "isolated guest. The next exact readout carries the count. Never use a visible "
                            "empty-string assertion to represent spaces. "
                            "For a multi-user case use local_text_file and the verified switch control. "
                            "After normal exit use click point:1:120 to launch as the second standard Windows "
                            "user on the same disk. After that user exits click point:1:120 to return to the "
                            "first. Switch again for every required return to the other user. point:1:1 always reopens as the current user. "
                            "Record exact reads in each session. Launcher clicks wait for normal exit and "
                            "the new foreground, so omit redundant wait steps around those clicks.")
                    else:
                        packet["tools"]["profile_evidence"] += " No user switch."
            runtime._desktop_catalogue = packet["tools"]
            packet["tools"]["guest_ui"] = discovery
            if discovery.get("status")=="available" and "close" in discovery.get("diagnostics",[]):
                packet["tools"]["controls"]["close"]="Request normal application close. Leave label and value empty. Verify exit, then use the launch catalogue if reopening."
            governance.atomic(runtime.cycle/"evidence"/("guest-ui-"+governance.digest(row)[:16]+".json"),discovery)
    elif build.get("provider") == "windows_python_source" and hasattr(runtime, "_desktop_catalogue"):
        packet["tools"] = runtime._desktop_catalogue
    return packet, prepared


def _noninteractive_coverage(coverage, assisted):
    return coverage == "noninteractive" or (coverage == "unsupported" and not assisted)


def _can_replay(coverage, steps, program, plan):
    if not steps:
        return False
    if program["requires_interaction"]:
        return True
    # A complete startup observation can explicitly decline input. Never
    # promote an action, unsupported case or missing transition to a read.
    return (coverage=="complete" and plan.get("requires_change") is False
            and all(s["verb"]=="expect" and s["label"].startswith("readout:") for s in steps))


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
    if program.get("local_text_file"):
        scenario["local_text_file"]=program["local_text_file"]
    original = scenario["steps"]
    error = reason
    replay=_can_replay(coverage,original,program,plan)
    phases = ("script", "fallback") if replay else ("fallback",)
    if not interactive and not assisted and (not replay or coverage in ("unsupported","explore")):
        return unavailable(row, reason)

    def prepare_script():
        nonlocal prepared
        if phase != "script" and original:
            preserve_expectations(original, scenario["steps"])
        _, check = desktop_context(assignment, scenario, runtime.config, [row])
        qa.approved_oracle_selection(assignment, check, [row])
        governance.atomic(folder / (phase + ".json"), scenario)
        owned, prepared = prepared, None
        if (plan or assignment["test_scope"].get("oracle_ref")) and plan["requires_change"]:
            from supervisor.desktop_tools import require_readout_change
            require_readout_change(scenario["steps"])
        (measured,) = qa._run_native(
            assignment, None, runtime, [row], dynamic_scenario=scenario,
            **({"prepared": owned} if owned else {}))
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

    retry_transport = False
    for phase in phases:
        if phase == "fallback" and retry_transport:
            if runtime.operator_stop():
                raise TimeoutError("Stopped before fresh observation")
            phase = "repair"
        if phase == "fallback":
            # The operator can change this during a long-running replay.
            if qa_activity.enabled(runtime.config):
                phase = "assisted"
            elif interactive:
                phase = "manual"
            else:
                break
        if runtime.should_stop():
            raise TimeoutError("QA time budget exhausted")
        try:
            qa_activity.note(runtime, phase, [row])
            if phase == "assisted":
                from supervisor import assisted_qa
                qa_activity.note(runtime,"assisted_trigger",[row],detail=error)
                # Release any preview before troubleshooting. No guest handle goes to Recovery.
                stack.close()
                prepared = None
                scenario["steps"] = assisted_qa.repair(assignment,runtime,row,plan,original,error)
                if runtime.should_stop() or not qa_activity.enabled(runtime.config):
                    raise ValueError("Assisted QA stopped before independent replay")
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
            # Only a malformed observation transport permits one identical
            # replay on a fresh guest. No fallback for failed assertions.
            retry_transport = (phase == "script" and prepared is None
                               and re.fullmatch(r"Native check blocked: Invalid control character at: "
                                                r"line [0-9]+ column [0-9]+ [(]char [0-9]+[)]", error))
    return unavailable(row,(reason+" | " if coverage=="partial" else "")+error)


def unavailable(row, reason):
    return qa._blocked(row,"Testing unavailable: "+reason[:800],prerequisite="QA capability unavailable")

def _desktop_target(platform, builds, row, plan, catalogue):
    return (
        platform in ("windows", "linux")
        and platform in builds
        and ("native" in qa._oracle_methods(row) or source_component(row, builds))
        and not plan.get("independent_trace")
        and not any(row["id"] in c["requirements"] for c in catalogue.values())
    )


def _ordinary_groups(eligible, catalogue):
    components = [r for r in eligible if r["target"].get("capability") == "component"]
    groups = [eligible]
    if components and len(components) < len(eligible) and not catalogue:
        groups = [components, [r for r in eligible if r not in components]]
    # Keep large independent selections within a manageable planning and review context.
    if not catalogue:
        size = 4 if any(r["target"]["platform"] == "web" for r in eligible) else 12
        groups = [part[i:i+size] for part in groups for i in range(0,len(part),size)]
    return groups


def _group_retests(assignment, runtime, eligible, catalogue):
    """Keep new planning separate from repeatable browser scenarios on the same candidate."""
    if (catalogue or assignment.get("purpose") != "final" or
            qa._native_policy(runtime).get("provider") != "static_web"):
        return _ordinary_groups(eligible, catalogue)
    try:
        ledger = cc.read_json(Path(runtime.config["state_dir"]) / "state.json")["criteria"]
        fresh, repeat = [], []
        for row in eligible:
            last = ledger[cc.criterion_key(row)]
            reuse = (last["status"] == "passed" and last.get("current_evidence")
                     and last["candidate_manifest_sha256"] == assignment["candidate_manifest_sha256"]
                     and row["target"]["platform"] == "web")
            (repeat if reuse else fresh).append(row)
    except (KeyError, OSError, TypeError, ValueError):
        return _ordinary_groups(eligible, catalogue)
    # This is only a grouping hint. Each group still validates the exact receipt and scope.
    return _ordinary_groups(fresh, catalogue) + _ordinary_groups(repeat, catalogue)


def _retry_static_gaps(assignment, runtime, eligible, results, catalogue):
    """One bounded second pass after all initial attempts. Never reroll a product failure."""
    if catalogue or qa._native_policy(runtime).get("provider") != "static_web":
        return
    from supervisor.sprint_runtime import ObserverUnavailable
    retry = []
    notes = {}
    for row in eligible:
        key = qa._target_key(row)
        result = results.get(key, {})
        if row["target"]["platform"] != "web" or result.get("status") != "blocked":
            continue
        reason = result["observed"].removeprefix("Testing unavailable: ")
        if not reason.startswith(("Native check blocked: inconclusive at ",
                                  "Independent QA could not establish ", "QA selection remains invalid")):
            continue
        retry.append(row)
        notes[key] = reason[:700]
    if retry and runtime.config.get("state_dir"):
        from native_qa import integration
        policy = integration.policy(runtime.config)
        root = Path(runtime.config["state_dir"])
        if policy and (root / "native-qa"/"native.sqlite").exists():
            manager = integration.manager(root, policy, readonly=True)
            if any(lease["project"] == policy["project"] for lease in manager.status()["leases"]):
                raise ValueError("Prior browser lease still owned")
    for group in _ordinary_groups(retry, {}):
        if not group or runtime.should_stop() or (hasattr(runtime, "remaining") and runtime.remaining() < 60):
            return
        packet = [dict(id=row["id"],reason=notes[qa._target_key(row)]) for row in group]
        qa_activity.note(runtime,"correction",group,detail="Retesting inconclusive browser checks")
        try:
            retest = qa.execute(dict(assignment,criteria=group), runtime, retry_notes=packet)
        except ObserverUnavailable:
            continue
        for result in retest["results"]:
            key = qa._target_key(result)
            if key not in notes:
                raise ValueError("Unexpected browser retest target")
            results[key] = result


def execute(assignment, runtime):
    """Report unavailable checks as blockers. Invalid evidence still fails admission."""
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
    for row in eligible[:]:
        if source_component(row, builds) and _desktop_target("windows", builds, row, plans.get(row["id"], {}), catalogue):
            eligible.remove(row)
            missing[qa._target_key(row)] = qa._blocked(row, "Requires combined source and desktop observations")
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
        qa_activity.note(runtime, "missing", [row], detail=reason.split(". Requires ", 1)[0])
    def record_ordinary_results(ordinary):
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

    # Keep the low-cost checks independent of VM startup and GUI planning.
    # A rejected launch/test command must not discard unrelated component checks.
    groups = _group_retests(assignment, runtime, eligible, catalogue)
    for group in groups:
        if not group:
            continue
        subset = dict(assignment, criteria=group)
        from supervisor.sprint_runtime import ObserverUnavailable
        try:
            ordinary = qa.execute(subset, runtime)
        except ObserverUnavailable as exc:
            ordinary = {"results": [unavailable(row, str(exc)) for row in group]}
        record_ordinary_results(ordinary)
    if desktop_rows:
        from supervisor import qa_batch
        start_calls = getattr(runtime, "calls", 0)
        desktop_results = qa_batch.execute(assignment, runtime, desktop_rows)
        if plans:
            qa._judge(assignment, runtime, desktop_results, plans)
        results.update(desktop_results)
        qa_batch.report(assignment, runtime, desktop_rows, results, start_calls)

    _retry_static_gaps(assignment, runtime, eligible, results, catalogue)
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
