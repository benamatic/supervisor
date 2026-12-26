"""Initialize and compile operator-approved agency plans without editing product source."""
import argparse
import ast
import hashlib
import json
import os
import shutil
from pathlib import Path, PurePosixPath
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "supervisor"))
import approved_plan

def read(p):
    return json.loads(p.read_text(encoding="utf-8-sig"))

def write(p, text):
    p.parent.mkdir(parents=True, exist_ok=True)
    with p.open("x", encoding="utf-8", newline="\n") as f:
        f.write(text)

def dump(p, obj):
    write(p, json.dumps(obj, indent=2, ensure_ascii=False) + "\n")

def native_root(work, selected=None):
    """Retain the installation choice across guided and delegated continuation."""
    progress = work / "agency/onboarding.json"
    bound = read(progress).get("native_resource_binding") if progress.exists() else None
    selection = work / "agency/native-qa-install.json"
    if bound:
        selection = work / "agency/native-resource-bindings" / bound["identity"] / "install.json"
    if not selected and not selection.exists():
        configured = os.environ.get("SUPERVISOR_NATIVE_QA_ROOT")
        if configured and (Path(configured) / "capabilities.json").is_file():
            selected = Path(configured)
        elif not configured:
            managed = Path.home() / ".supervisor" / "native-qa"
            if (managed / "capabilities.json").is_file():
                selected = managed
    if selected:
        selected = selected.resolve()
        if selection.exists() and read(selection)["root"] != str(selected):
            raise ValueError("Native installation changed; review the existing workspace selection")
        if not selection.exists():
            dump(selection, {"root": str(selected)})
        return selected
    return Path(read(selection)["root"]) if selection.exists() else None


def project_control(source):
    base = Path(os.environ.get("LOCALAPPDATA", Path.home() / ".local" / "share"))
    identity = hashlib.sha256(os.path.normcase(str(source.resolve())).encode("utf-8")).hexdigest()[:24]
    return base / "Supervisor" / "projects" / identity


def select_workspace(args):
    work = args.workspace.resolve()
    external = project_control(work)
    if args.doctor:
        return external if (external / "agency/profile/project.json").is_file() else work
    if args.mode == "adopt" and args.source is None and not (work / "agency/onboarding.json").exists():
        args.source = work
    if args.mode == "adopt" and args.source and args.source.resolve() == work:
        print("Adopting current project:", work)
        print("Supervisor control workspace:", external)
        return external
    if not args.mode and args.source is None and (external / "agency/KICKOFF.md").exists():
        print("Supervisor control workspace:", external)
        return external
    if (not args.mode and not args.continue_onboarding and not args.approve and not args.prepare
            and args.discovery_turn is None and work != ROOT and ROOT.is_relative_to(work)
            and ((work / ".git").exists() or any((work / name).exists() for name in
                 ("package.json", "pyproject.toml", "Cargo.toml", "go.mod", "src", "app")))):
        print("Existing project detected. Supervisor control workspace:", external)
        return external
    return work

def init(work, create_product=True, mode=None, runtime=None):
    a = work / "agency"
    if work == ROOT or work.is_relative_to(ROOT):
        raise ValueError("Open the parent of the supervisor clone")
    a.mkdir(parents=True, exist_ok=True)
    if create_product:
        (work / "product").mkdir(exist_ok=True)
    if runtime:
        runtime = runtime.resolve()
        if mode is None and not (runtime / "python.exe").is_file():
            raise ValueError("Provisioned runtime must contain python.exe")
        record = a / "runtime.json"
        if (runtime / "python.exe").is_file() and not record.exists():
            dump(record, {"root": str(runtime)})
    checkout = ROOT.relative_to(work).as_posix() if ROOT.is_relative_to(work) else ROOT.as_posix()
    onboard_script = f"{checkout}/tools/onboard.py"
    guidance = work / "AGENTS.md"
    section = (f"\n## Supervisor agency\nRead agency/KICKOFF.md. Use `{onboard_script}` "
               "from this workspace to plan the complete requested milestone. For an existing project "
               "infer adoption from the user's request, locate its source, brief, roadmap and acceptance evidence, "
               "then run --mode adopt. Use --delegate when asked to plan and finish the project autonomously. "
               "Use the current session's project context to supply the full roadmap, "
               "a concise --handoff and targeted --reference documents. Answer questions "
               "from available evidence first and resume the same intake. "
               "Keep source editable and agency/ "
               "operator-controlled. Persist the selected onboarding mode before planning. "
               "Verify that every requested outcome has a requirement and sprint coverage, with "
               "acceptance prerequisites visible and detailed checks selected during execution, "
               "before launching continuous work.\n")
    if not guidance.exists():
        write(guidance, section.lstrip())
    elif "## Supervisor agency" not in guidance.read_text(encoding="utf-8-sig"):
        with guidance.open("a", encoding="utf-8") as f:
            f.write(section)
    if not (a / "discovery.json").exists():
        dump(a / "discovery.json", {"idea": "", "users": "", "journeys": [], "platform": "",
            "data_integrations": "", "priorities": [], "constraints": [], "delivery": "",
            "success": [], "assumptions": [], "open_questions": []})
    if not (a / "KICKOFF.md").exists():
        write(a / "KICKOFF.md", f"""# Agency kickoff
Run commands from the control workspace using `python -B "{onboard_script}"`.
The Supervisor checkout is `{checkout}`. The client's project source may be elsewhere.

Resolve the client's intent first and use the corresponding onboarding workflow.
- Guided idea: `--mode guided`, then `--discovery-turn TEXT` as needed.
- Supplied specification: `--mode brief --objective TEXT --spec PATH`.
- Existing project: `--mode adopt --source PATH --objective TEXT --spec PATH`.

## Session intake

Use the current session's context and project files to fill a concise, nonsecret
handoff. Supply it with `--handoff PATH`. Include these fields in Markdown.

- Source and identity — absolute product directory and project name.
- Checkpoint — commit or tree identity when available, completed work and known failures.
- Objective and roadmap — full requested milestone, document paths and original
  acceptance IDs and criteria. Pass documents with `--spec`, `--acceptance-matrix`
  and repeated `--reference` where available.
- Constraints and authority — scope, permissions, prohibited actions and delivery boundary.
- Tools and evidence — actual build/test commands, runtime path, candidate-bound
  results and any configured guest provider. Mark unknown values explicitly.

Example — Source: C:/Projects/tally; checkpoint: commit abc123, increment missing;
objective: complete README.md; constraints: local changes authorized;
tools: C:/Python315/python.exe -m unittest discover; guest: unknown.
Use real values from the session and evidence. Ask the session agent to resolve
technical gaps from the project first. Ask the user only for consequential
missing intent or permission. Never invent commands, paths or results.

For a request such as "Here is my mostly finished project and roadmap; finish it",
select adoption directly. Locate the actual source and milestone evidence using the
workspace and any external paths supplied by the client. Use the full objective and
proceed with delegated planning and execution
when the request authorizes it. Ask only about consequential ambiguity or unavailable
prerequisites. The user does not need to choose a CLI mode or conduct an interview.
An existing `product/` (or another separate source folder) alongside the supervisor
checkout or elsewhere on disk is a valid adoption source. Use its actual path as
--source and supply roadmap and acceptance document paths even when they are in
other folders. The product can remain in its existing location. If the client requests
an isolated working copy, create and verify that copy before adoption and preserve the
original project and its history. If the source contains the checkout or control files,
select a disjoint product source or control layout before preparation.
Inspect project manifests, README files, existing tests, roadmap, issue lists and handoffs
to identify the product root and actual test/build needs. Ignore unrelated folders, the
Supervisor checkout and generated state when choosing the product. If there are several
relevant brief documents, assemble their full milestone intent and source references into
an operator-owned specification in agency/ and pass that file with --spec. Use an existing
structured acceptance matrix when available. A prose roadmap alone is sufficient for intake.
For brief or adoption, let onboard.py analyze the evidence and generate the plan.
Supply an existing JSON acceptance matrix via --acceptance-matrix PATH when available.
Preserve the original case IDs and the full client objective.
Identify the current source/checkpoint and prior accepted evidence before planning.
Read the complete milestone, requirements, issue ledger and handoffs. Include all
requested outcomes, dependencies, live acceptance gates and regression obligations
in agency/plan.json. Report unavailable tooling and evidence as blockers.
The direct prepare.py project command consumes a previously authored task contract;
it performs no discovery or roadmap planning. Use onboard.py for project onboarding.
Add --delegate only when the client explicitly authorizes local planning and
execution, such as a request to infer the roadmap and complete the project autonomously.
For delegated work supply --runtime PATH and, when needed,
--commands-file PATH. Continue interrupted planning with --continue-onboarding.
Delegated onboarding automatically uses the provisioned runtime recorded in
`agency/runtime.json` when available. Provision or locate a compatible runtime if it is
missing. Use --plan-only when the operator requests approved planning without launching.
When agency/onboarding.json exists, honor its saved mode and input.
Prepared profiles use `{checkout}/supervisor/agency.py` with their existing profile
for status, inspect, dashboard, serve or explicit resume.
Inspect the actual requirement and task coverage before dispatch. Use continuous
serve for full milestone execution; --cycles 1 is for a requested bounded trial.
Never restart a stop or reconciliation automatically.

For guided discovery, read agency/discovery.json and any existing plan.json.
Ask the client for their rough idea if missing. Save partial answers after each exchange. For quick start,
ask about users, one essential journey, platform, data, constraints and observable success.
Offer defaults and ask only consequential follow-ups. For detailed planning explore
integrations, UI, delivery and risks. Resume from saved answers.
For a guided plan use onboard.py --help and `{checkout}/examples/onboarding/plan.json`.
Include independently reviewed Python
blackbox test modules for each requirement. Follow the example assertion format: literal
check command arrays and comparisons of result output or exit code with literal values.
The trusted runner interprets generated checks as data. Show the brief, design, roadmap, tasks,
assertions and assumptions to the client. In manual mode obtain explicit approval
of the exact plan hash before compiling. In delegated mode the independent review
and host-owned approval authorize the plan. Never weaken assertions to pass implementation.
""")
    stage = ("resume the prepared supervisor workflow" if (a / "profile/project.json").exists()
             else "review the existing plan and continue approval" if (a / "plan.json").exists()
             else "review the full project intake and plan" if mode in ("brief", "adopt")
             else "resume discovery from saved answers" if mode == "guided"
             else "choose the onboarding workflow from my project request")
    print("Ask Codex: Read AGENTS.md and agency/KICKOFF.md, then " + stage + ".")
    print("Read", a / "KICKOFF.md")

def bind_desktop_recipe(recipe, registration):
    """Bind an approved desktop recipe to the verified registered template."""
    from copy import deepcopy
    result = deepcopy(recipe)
    if registration.get("vm"):
        vm = registration["vm"]
        existing = result.get("deployment", {}).get("config", {}).get("vm")
        if existing and existing != vm:
            raise ValueError("Approved desktop recipe is bound to a different verified template")
        result.setdefault("deployment", {}).setdefault("config", {}).setdefault("vm", vm)
        if result.get("guest_build"):
            result["guest_build"].setdefault("vm", vm)
            guest = result["guest_build"]
            if guest["vm"] != vm and (not guest.get("name") or not guest.get("contract")
                                      or guest.get("platform") != result.get("deployment", {}).get("kind")):
                raise ValueError("Separate build role requires a compatible named build contract")
    return result


def compile_plan(work, approved, runtime, *, evidence=None):
    a = work / "agency"
    plan = read(a / "plan.json")
    fingerprint = hashlib.sha256((a / "plan.json").read_bytes()).hexdigest()
    if approved != fingerprint:
        raise ValueError("Approval must match the SHA256 of the reviewed plan.json: " + fingerprint)
    progress = a / "onboarding.json"
    if progress.exists():
        state = read(progress)
        if state.get("mode") in ("brief", "adopt"):
            if plan.get("desktop_scope") != state.get("desktop_scope"):
                raise ValueError("Plan desktop scope differs from the saved intake")
            import adoption
            if evidence is None:
                evidence = adoption.intake_evidence(state)
            else:
                adoption.recheck_intake(state)
            if evidence["source_id"] != state.get("source_id"):
                raise ValueError("Source changed since onboarding; review a new revision")
            adoption.validate_provenance(plan, evidence)
    artifacts = approved_plan.render(plan, fingerprint)
    out = a / "compiled"
    if out.exists():
        # Complete only a partial copy of the exact approved artifacts. Preserve
        # any changed or unexpected contents for the revision workflow.
        from inventory import verify_plain_tree
        verify_plain_tree(out)
        for path in out.rglob("*"):
            if path.is_file():
                name = path.relative_to(out).as_posix()
                if name not in artifacts or path.read_bytes() != artifacts[name].encode("utf-8"):
                    raise ValueError("Compiled output differs from the reviewed plan")
        for name, content in artifacts.items():
            if not (out / name).exists():
                write(out / name, content)
    else:
        with tempfile.TemporaryDirectory(prefix="compile-", dir=a) as temp:
            staged = Path(temp) / "compiled"
            staged.mkdir()
            for name, content in artifacts.items():
                write(staged / name, content)
            approved_plan.verify(a / "plan.json", fingerprint, staged)
            staged.rename(out)
    approved_plan.verify(a / "plan.json", fingerprint, out)
    import onboarding_stages
    state = read(progress) if progress.exists() else {}
    record = onboarding_stages.contract(a, plan, fingerprint, state, evidence)
    onboarding_stages.checkpoint(a, "discovery", record["identity"], "approved", contract=record["identity"])
    if progress.exists() and not state.get("delegated") and state.get("stage") not in ("prepared", "launched", "completed"):
        import governance
        state["stage"] = "approved"
        governance.atomic(progress, state)
    if runtime:
        prepare(work, runtime)


def prepare(work, runtime, source=None, commands=None, codex=None, static_root=None, *, evidence=None):
    from project_commands import load as load_commands
    a = work / "agency"
    out = a / "compiled"
    approval = read(out / "approval.json")
    progress = a / "onboarding.json"
    state = {}
    if progress.exists():
        state = read(progress)
        if state.get("mode") in ("brief", "adopt"):
            import adoption
            if evidence is None:
                evidence = adoption.intake_evidence(state)
            else:
                adoption.recheck_intake(state)
            if evidence["source_id"] != state.get("source_id"):
                raise ValueError("Source changed since onboarding; review a new revision")
            adoption.validate_provenance(read(a / "plan.json"), evidence)
        if state.get("mode") == "adopt" and not commands:
            import adoption
            commands = a / "commands.json"
            if not commands.exists():
                plan = read(a / "plan.json")
                dump(commands, plan.get("project_commands") or adoption.commands_for(evidence))
    if hashlib.sha256((a / "plan.json").read_bytes()).hexdigest() != approval["plan_sha256"]:
        raise ValueError("Plan changed after approval")
    approved_plan.verify(a / "plan.json", approval["plan_sha256"], out)
    static_root = native_root(work, static_root)
    import onboarding_stages
    contract_id = onboarding_stages.project(a)["contract_identity"]
    if contract_id and (not state.get("delegated") or not (a / "resource-plan.json").is_file()):
        selection = a / "native-qa-install.json"
        if state.get("native_resource_binding"):
            selection = a / "native-resource-bindings" / state["native_resource_binding"]["identity"] / "install.json"
        operation_plan = onboarding_stages.resource_plan(a, contract_id, runtime, commands,
                                                        selection if selection.is_file() else None, [])
        onboarding_stages.checkpoint(a, "provisioning", operation_plan["identity"], "pending", contract=contract_id)
        onboarding_stages.verify_resource_plan(a, operation_plan)
    generated = a / "native-static-commands.json"
    plan = read(a / "plan.json")
    from native_qa.setup import registered_capabilities
    def registration_for(platform):
        if platform in ("windows", "linux"):
            sys.path.insert(0, str(ROOT / "supervisor"))
            from native_qa.setup import select_registration
            return select_registration(static_root, platform)
        registrations = registered_capabilities(static_root)
        registration = registrations.get(platform, {})
        if registration and not registration.get("verified"):
            raise ValueError("Unverified " + platform + " registration; run native_setup repair")
        return registration

    live = dict(plan.get("guest_acceptance", {}))
    if static_root and live and not plan.get("native_checks"):
        registered = registered_capabilities(static_root)
        supplied = load_commands(commands).get("native_qa", {}).get("builds", {}) if commands and commands.exists() else {}
        available = set(supplied) | set(plan.get("native_builds", {})) | {p for p, item in registered.items()
                                    if item.get("project_defaults", {}).get("build")}
        live = {rid: platform for rid, platform in live.items()
                if platform in available or "blocked" not in plan["checks"][rid]}
    if static_root and live and not plan.get("native_checks"):
        data = load_commands(commands) if commands and commands.exists() else {
            "test_commands": [["python.exe", "-B", "-m", "unittest", "discover", "-v"]],
            "validation_commands": []}
        native = data.setdefault("native_qa", {})
        native.setdefault("project", "project-" + hashlib.sha256(str(work).encode()).hexdigest()[:12])
        native.setdefault("install_root", str(static_root.resolve()))
        native.setdefault("checks", [])
        native.setdefault("guest_acceptance", {}).update(live)
        registered = registered_capabilities(static_root)
        for platform in set(live.values()):
            builds = native.setdefault("builds", {})
            if platform not in builds and platform in plan.get("native_builds", {}):
                builds[platform] = plan["native_builds"][platform]
            if platform not in builds:
                defaults = registered.get(platform, {}).get("project_defaults", {})
                if not defaults.get("build"):
                    raise ValueError("Approved desktop build recipe is missing for " + platform)
                builds[platform] = defaults["build"]
            registration = registration_for(platform)
            vm = registration.get("vm")
            if vm:
                builds[platform] = bind_desktop_recipe(builds[platform], registration)
                builds[platform].setdefault("deployment", {}).setdefault("config", {}).setdefault("vm", vm)
                if builds[platform].get("guest_build"):
                    builds[platform]["guest_build"].setdefault("vm", vm)
                if platform in plan.get("native_apps", {}):
                    builds[platform]["deployment"]["config"]["node_app"] = plan["native_apps"][platform]
        if generated.exists() and read(generated) != data:
            raise ValueError("Generated native configuration changed; review a new revision")
        if not generated.exists():
            dump(generated, data)
        commands = generated
    if static_root and read(a / "plan.json").get("native_checks"):
        plan = read(a / "plan.json")
        platforms = {x["platform"] for x in plan.get("native_checks", [])}
        if not platforms:
            raise ValueError("Approve native checks before selecting native QA infrastructure")
        registered = registered_capabilities(static_root)
        data = load_commands(commands) if commands and commands.exists() else {
            "test_commands": [["python.exe", "-B", "-m", "unittest", "discover", "-v"]],
            "validation_commands": []}
        native = data.setdefault("native_qa", {})
        native.update(project="project-" + hashlib.sha256(str(work).encode()).hexdigest()[:12],
                      install_root=str(static_root.resolve()), checks=plan["native_checks"])
        builds = native.setdefault("builds", {})
        for platform in sorted(platforms):
            if platform == "windows":
                registration_for(platform)
            if platform in builds:
                continue  # The operator's approved runtime takes precedence.
            if platform in plan.get("native_builds", {}):
                builds[platform] = plan["native_builds"][platform]
                continue
            paths = [path for check in plan["native_checks"] if check["platform"] == platform
                     for path in check["paths"]]
            web_stack = plan.get("native_web_runtime")
            static_assets = (web_stack == "static" or
                (web_stack is None and any(Path(p).name == "index.html" for p in paths)
                 and not any(p.endswith(("package.json", ".ts", ".tsx", ".py", ".csproj", ".go"))
                             for p in paths)
                 and not ((source or work / "product") / "package.json").exists()))
            if platform == "web" and static_assets and "static_web" in registered:
                builds[platform] = {"provider": "static_web", "deployment": {
                    "kind": "static_web", "runtime": registered["static_web"]["runtime"]}}
                continue
            defaults = registered.get(platform, {}).get("project_defaults", {})
            if not defaults.get("build"):
                raise ValueError("Supply an approved isolated build/runtime recipe for " + platform)
            builds[platform] = defaults["build"]
            if defaults.get("node"):
                native.setdefault("nodes", {})[platform] = defaults["node"]
        for platform in sorted(platforms):
            registration = registration_for(platform)
            if registration.get("vm") and platform in ("windows", "linux"):
                builds[platform] = bind_desktop_recipe(builds[platform], registration)
            if registration.get("managed_node"):
                from native_qa.enrollment import validate_app
                app = plan.get("native_apps", {}).get(platform)
                if not app:
                    raise ValueError("Approve native_apps metadata for " + platform)
                deployment = builds[platform]["deployment"]
                if deployment.get("kind") != platform:
                    raise ValueError("Native deployment platform differs")
                config = deployment.setdefault("config", {})
                if config.get("template", "base") != "base":
                    raise ValueError("Managed Android enrollment requires the base template")
                builds[platform] = bind_desktop_recipe(builds[platform], registration)
                config = builds[platform]["deployment"]["config"]
                config.setdefault("template", "base")
                config.setdefault("app", "application")
                config["node_app"] = validate_app(platform, app)
                if platform in ("windows", "linux"):
                    config.setdefault("vm", registration["vm"])
                native.setdefault("nodes", {})[platform] = registration["node"]
        if generated.exists() and read(generated) != data:
            raise ValueError("Generated native configuration changed; preserve it and review a new revision")
        if not generated.exists():
            dump(generated, data)
        commands = generated
    elif generated.exists() and (not commands or commands == a / "commands.json"):
        commands = generated
    profile_workspace = a / "profile"
    if profile_workspace.exists():
        profile = profile_workspace / "project.json"
        if profile.is_file():
            import agency
            cfg = agency.config_from(profile)
            if (cfg.get("approved_plan", {}).get("sha256") != approval["plan_sha256"]
                    or Path(cfg["source_root"]) != (source or work / "product").resolve()
                    or Path(cfg["execution_worker"]["root"]) != runtime.resolve()):
                raise ValueError("Existing profile differs from the approved source or runtime")
            print("Prepared", profile)
            return
        # Prior releases wrote directly into this directory. Retain a partial
        # preparation intact and retry using the transactional preparer.
        from inventory import verify_plain_tree
        verify_plain_tree(profile_workspace)
        import uuid
        profile_workspace.rename(a / ("profile-incomplete-" + uuid.uuid4().hex))
    argv = [sys.executable, "-B", str(ROOT / "tools/prepare.py"), "project",
        "--workspace", str(a / "profile"), "--runtime", str(runtime), "--source", str(source or work / "product"),
        "--tasks", str(out / "tasks.json"), "--objective", read(a / "plan.json")["brief"],
        "--protected-suite", str(out / "suite"), "--protected-checks", str(out / "checks.json")]
    for name in state.get("source_excludes", []):
        argv += ["--source-exclude", name]
    import adoption
    intake = a / "intake-references"
    references = []
    for record in [*state.get("references", []),
                   *(state[key] for key in ("spec", "acceptance_matrix", "handoff") if state.get(key))]:
        path = Path(record["path"])
        if adoption.sensitive(path):
            raise ValueError("Provide a nonsecret reference copy for engineering access: " + str(path))
        content = path.read_bytes()
        if hashlib.sha256(content).hexdigest() != record["sha256"]:
            raise ValueError("Intake reference changed: " + str(path))
        intake.mkdir(exist_ok=True)
        pinned = intake / (record["sha256"] + "-" + path.name)
        if pinned.exists():
            if pinned.read_bytes() != content:
                raise ValueError("Pinned intake reference changed: " + str(pinned))
        else:
            from uuid import uuid4
            temporary = intake / (uuid4().hex + ".tmp")
            temporary.write_bytes(content)
            temporary.replace(pinned)
        references.append({"origin": str(path), "path": str(pinned), "sha256": record["sha256"]})
        argv += ["--codex-read-root", str(pinned)]
    if references:
        index = intake / "index.json"
        if index.exists() and read(index) != references:
            raise ValueError("Pinned intake reference index changed")
        if not index.exists():
            dump(index, references)
        argv += ["--codex-read-root", str(index)]
    if commands:
        argv += ["--commands-file", str(commands)]
    else:
        argv += ["--test-command", '["python.exe","-B","-m","unittest","discover","-v"]']
    if codex:
        argv += ["--codex", str(codex)]
    argv += ["--approved-plan", str(a / "plan.json"), "--plan-sha256", approval["plan_sha256"]]
    delegation = a / "delegation-approval.json"
    if delegation.exists():
        argv += ["--delegation-record", str(delegation)]
    subprocess.run(argv, check=True)
    adoption.record_prepared(a, a / "profile/project.json")
    print("Prepared", a / "profile/project.json")


def doctor(work=None, runtime=None, commands=None):
    import engines
    import engine_settings
    settings = work / "agency" if work else Path.cwd() / "agency"
    roles = ["onboarding", *engine_settings.ROLES[1:]]
    checked, readiness = {}, {}
    for role in roles:
        selection = engine_settings.resolve(settings, role)
        key = tuple(sorted(selection.items()))
        if key not in checked:
            checked[key] = engines.readiness(settings, role, probe=True)
        readiness[role] = checked[key]
    results = {"windows": os.name == "nt", "git": shutil.which("git"), "engines": readiness}
    import adoption
    results["containing_windows_job"] = adoption.in_windows_job()
    results["appcontainer"] = "Validated by the trusted runner during execution"
    profile = work / "agency/profile/project.json" if work else None
    if profile and profile.is_file():
        import agency
        import project_runner
        import routed
        try:
            config = agency.config_from(profile)
            project_runner.validate(config)
            project_runner.runtime(config)
            tasks = read(Path(config["tasks_file"]))
            if isinstance(tasks, dict):
                tasks = tasks["tasks"]
            blockers = {task["id"]: reason for task in tasks if (reason := routed.pending_prerequisites(config, task))}
            results["project"] = {"plan_sha256": config.get("approved_plan", {}).get("sha256"),
                                  "engineering_ready": True, "acceptance_resources_ready": not blockers,
                                  "engineering_commands": "Pinned runtime and project commands validated",
                                  "acceptance_prerequisites": blockers}
        except (OSError, ValueError, RuntimeError, agency.AgencyError) as exc:
            results["project"] = {"engineering_ready": False, "engineering_commands": str(exc)}
    elif commands:
        blockers = adoption.command_preflight(read(commands), runtime or adoption.discover_runtime())
        results["project"] = {"engineering_ready": not blockers, "command_prerequisites": blockers,
                              "acceptance_prerequisites": "Unknown until the project plan is compiled"}
    print(json.dumps(results, indent=2))
    return bool(results["windows"] and results["git"] and all(r["ready"] for r in results["engines"].values())
                and results.get("project", {}).get("engineering_ready", True))

def discovery_turn(work, answer):
    """Run a fresh read-only onboarding role and persist its response."""
    import engines
    a = work / "agency"
    if not (a / "discovery.json").is_file():
        raise ValueError("Initialize the workspace first")
    if (a / "compiled").exists() or (a / "plan.json").exists():
        raise ValueError("Preserve the existing plan; use a new revision workspace")
    current = read(a / "discovery.json")
    example = read(ROOT / "examples/onboarding/plan.json")
    prompt = ("Conduct a short product discovery interview. Return only a JSON object with "
              "discovery (the updated discovery object), questions (array of concise strings), "
              "and plan (null while consequential questions remain, otherwise a complete plan). "
              "Preserve previous answers. Ask about users, journeys, platform, data, constraints, "
              "delivery and observable success. Offer defaults. For the plan use the exact structure "
              "of the example and include meaningful independent blackbox assertions. "
              "Each task criteria array must exactly copy the text of its referenced requirements "
              "in requirement_ids order. Each check must name an existing unittest.TestCase method "
              "that calls supervisor_blackbox.check and asserts its output against a literal. "
              + approved_plan.CHECK_FORMAT + " " + approved_plan.STRATEGY_FORMAT + " "
              "When the client requires platform UI behavior, add native_platforms to the relevant "
              "requirements and native_checks to the plan. Each native check needs id, platform "
              "(web, windows, linux, android or ios), requirements, paths and actions. Actions use "
              "operation plus literal selector, text, path, app, operator or expected fields as "
              "appropriate. End with an assert of observable user state. Prefer short journeys and "
              "semantic selectors. For static-only websites set native_web_runtime to static. "
              "For server or bundled applications select the appropriate isolated runtime. "
              "Optionally propose qa_dependencies keyed by requirement ID with paths, depends_on and "
              "complete. Set complete only after reviewing the entire dependency boundary with the client. "
              "For managed Android projects include native_apps.android with bundle and activity, "
              "and native_builds only when an approved isolated build recipe is available. "
              "Do not approve or implement anything.\nCurrent discovery: " + json.dumps(current) +
              "\nClient answer: " + answer + "\nPlan example: " + json.dumps(example))
    cfg = {"mode": "project", "protected_codex_permissions": True, "_config_path": str(a),
           "codex": [shutil.which("codex") or "codex"]}
    with tempfile.TemporaryDirectory() as tmp:
        output = Path(tmp) / "response.json"
        engines.planning_request(cfg, "onboarding", Path(tmp), output, prompt, timeout=240)
        result = read(output)
    if not isinstance(result.get("discovery"), dict) or not isinstance(result.get("questions"), list):
        raise ValueError("Invalid discovery response")
    plan = result.get("plan")
    if result["questions"]:
        plan = None
    if plan is not None:
        # Task criteria are a derived view of the referenced requirement text.
        definitions = {r["id"]: r["text"] for r in plan["requirements"]}
        for task in plan["tasks"]:
            task["criteria"] = [definitions[rid] for rid in task["requirement_ids"]]
        approved_plan.render(plan, "unapproved")
    (a / "discovery.json").write_text(json.dumps(result["discovery"], indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    if plan is not None:
        dump(a / "plan.json", plan)
    print(json.dumps({"questions": result["questions"], "plan_ready": plan is not None}, ensure_ascii=False, indent=2))


def structured_discovery(work, args):
    import adoption
    import onboarding_plan as planning
    a = work / "agency"
    progress = a / "onboarding.json"
    state = read(progress)
    if (a / "plan.json").exists() or state.get("stage") != "discovery":
        raise ValueError("Preserve the existing onboarding plan")
    current = read(a / "discovery.json")
    fields = {k: planning.STRINGS if isinstance(v, list) else planning.STRING for k, v in current.items()}
    result = adoption.codex_request(
        "Conduct concise product discovery. Preserve previous answers and record the client's answer. "
        "Ask only consequential questions about missing intent or authority. Offer reasonable defaults. "
        "Return an empty questions list when the milestone is sufficiently defined. Never invent facts.",
        {"discovery": current, "answer": args.discovery_turn, "request": state["objective"]},
        planning.obj(discovery=planning.obj(**fields), questions=planning.STRINGS), settings_root=a)
    updated = result["discovery"]
    updated["open_questions"] = result["questions"]
    adoption.save(a / "discovery.json", updated)
    print(json.dumps({"questions": result["questions"]}, ensure_ascii=False))
    if result["questions"]:
        return
    objective = state["objective"] or updated["idea"]
    if not objective.strip() or not updated["success"]:
        raise ValueError("Discovery needs the product objective and observable success criteria")
    state.update(mode="brief", origin_mode="guided", stage="intake", objective=objective,
                 source=str(work / "product"), spec=adoption.input_record(a / "discovery.json"),
                 references=[], scope="local scoped implementation, verification and promotion",
                 decision_policy="reversible decisions within stated objective; no remote or destructive effects")
    adoption.save(progress, state)
    args.continue_onboarding = True
    args.discovery_turn = None
    adoption.run(sys.modules[__name__], work, args)


def main():
    p = argparse.ArgumentParser(description="Onboard the complete requested project: discover or adopt, plan, review, prepare and launch.")
    p.add_argument("--workspace", type=Path, default=Path.cwd())
    p.add_argument("--readiness-only", action="store_true", help="Measure restricted local readiness without dispatch")
    p.add_argument("--stage-status", action="store_true", help="Inspect saved discovery, provisioning and readiness evidence")
    p.add_argument("--doctor", action="store_true", help="Check host prerequisites")
    p.add_argument("--discovery-turn", help="Record a client answer or rough idea through a read-only Codex session")
    p.add_argument("--approve", help="SHA256 of explicitly approved agency/plan.json")
    p.add_argument("--prepare", action="store_true", help="Prepare a previously compiled approved plan")
    p.add_argument("--runtime", type=Path, help="Provisioned standalone Windows Python directory")
    p.add_argument("--mode", choices=("guided", "brief", "adopt"))
    p.add_argument("--source", type=Path, help="Existing product root for adoption; defaults to the current project workspace")
    p.add_argument("--editable-path", action="append", help="Approved relative editable path or directory ending in /; repeat as needed")
    p.add_argument("--opaque-tracked-secrets", action="store_true",
                   help="Authorize fingerprinting tracked sensitive files without including their contents in planning evidence")
    p.add_argument("--objective", help="Client request or brief")
    p.add_argument("--target-platform", choices=("windows", "linux"), help="Restrict this project's native acceptance to one desktop target")
    p.add_argument("--allowed-platforms", nargs="+", choices=("windows", "linux"), help="Allowed desktop targets for a scoped intake")
    p.add_argument("--spec", type=Path, help="Complete client specification or roadmap for brief or adoption intake")
    p.add_argument("--handoff", type=Path, help="Concise session handoff with project identity, progress and constraints")
    p.add_argument("--reference", type=Path, action="append", default=[],
                   help="Targeted nonsecret evidence document; repeat as needed")
    p.add_argument("--acceptance-matrix", type=Path,
                   help="JSON array of cases or requirements with IDs; require every supplied ID in the approved plan")
    p.add_argument("--delegate", action="store_true", help="Authorize local scoped planning, approval and execution")
    p.add_argument("--plan-only", action="store_true", help="Stop delegated onboarding after approved compilation, before launch")
    p.add_argument("--prepare-only", action="store_true", help="Prepare and verify the approved profile without dispatch")
    p.add_argument("--continue-onboarding", action="store_true", help="Continue the saved onboarding stage")
    p.add_argument("--commands-file", type=Path, help="Operator-owned pinned command configuration")
    p.add_argument("--rebind-native-resources", action="store_true", help="Review a pre-profile native resource replacement")
    p.add_argument("--binding-review", type=Path, help="Explicit resource replacement identity review")
    p.add_argument("--native-qa-root", "--native-static-root", dest="native_static_root", type=Path,
                   help="Smoke-checked native QA installation with project build templates")
    p.add_argument("--clarification", help="Add a client answer before delegated planning is approved")
    p.add_argument("--cycles", type=int, help="Bound the first delegated launch for a trial; omit for continuous project execution")
    args = p.parse_args()
    if args.rebind_native_resources:
        if not args.binding_review or not args.commands_file or not args.native_static_root:
            p.error("Resource rebind requires --binding-review, --commands-file and --native-qa-root")
        from preprofile_binding import rebind
        rebind(args.workspace.resolve(), args.binding_review.resolve(), args.commands_file.resolve(),
               args.native_static_root.resolve())
        return
    if args.allowed_platforms and not args.target_platform:
        p.error("--allowed-platforms requires --target-platform")
    if args.target_platform:
        from desktop_scope import validate
        try:
            validate({"target": args.target_platform, "allowed": args.allowed_platforms or [args.target_platform]})
        except ValueError as exc:
            p.error(str(exc))
    work = select_workspace(args)
    if args.stage_status:
        from onboarding_stages import project
        print(json.dumps(project(work / "agency"), indent=2, ensure_ascii=False))
        return
    if (args.spec or args.acceptance_matrix or args.handoff or args.reference) and not (args.mode or args.continue_onboarding):
        p.error("Intake documents must be supplied during brief or adoption onboarding")
    if args.plan_only and not (args.mode or args.continue_onboarding):
        p.error("--plan-only applies to brief or adoption onboarding")
    if args.readiness_only and (args.plan_only or args.prepare_only):
        p.error("--readiness-only excludes plan-only/prepare-only")
    if args.readiness_only and not (args.mode or args.continue_onboarding):
        if any((args.doctor, args.prepare, args.approve, args.discovery_turn is not None)):
            p.error("Choose one onboarding action")
        profile = work / "agency/profile/project.json"
        if not profile.is_file():
            p.error("Readiness requires a prepared profile or saved onboarding continuation")
        import adoption
        adoption.record_prepared(work / "agency", profile)
        if not adoption.verify_readiness(work / "agency", profile):
            raise ValueError("Readiness is blocked; inspect the recorded capability disposition")
        return
    if args.prepare_only and (args.plan_only or not (args.mode or args.continue_onboarding)):
        p.error("--prepare-only requires onboarding and cannot be combined with --plan-only")
    if not args.native_static_root and args.commands_file:
        installation = read(args.commands_file).get("native_qa", {}).get("install_root")
        if installation:
            args.native_static_root = (args.commands_file.parent / installation).resolve()
    if args.mode or args.continue_onboarding:
        if any((args.doctor, args.prepare, args.approve, args.discovery_turn is not None)):
            p.error("Choose one onboarding action")
        import adoption
        adoption.run(sys.modules[__name__], work, args)
    elif args.doctor:
        if not doctor(work, args.runtime, args.commands_file):
            raise SystemExit(1)
    elif args.prepare:
        args.native_static_root = native_root(work, args.native_static_root)
        if not args.runtime:
            p.error("--prepare requires --runtime")
        progress = work / "agency/onboarding.json"
        state = read(progress) if progress.exists() else {}
        commands = args.commands_file.resolve() if args.commands_file else work / "agency/commands.json"
        prepare(work, args.runtime.resolve(), source=Path(state["source"]) if state.get("source") else None,
                commands=commands if commands.exists() else None, static_root=args.native_static_root)
    elif args.discovery_turn is not None:
        progress = work / "agency/onboarding.json"
        if progress.exists() and read(progress).get("planner_version") == 2:
            structured_discovery(work, args)
        else:
            discovery_turn(work, args.discovery_turn)
    elif args.approve:
        args.native_static_root = native_root(work, args.native_static_root)
        compile_plan(work, args.approve, None)
        if args.runtime:
            progress = work / "agency/onboarding.json"
            state = read(progress) if progress.exists() else {}
            commands = args.commands_file.resolve() if args.commands_file else work / "agency/commands.json"
            prepare(work, args.runtime.resolve(), source=Path(state["source"]) if state.get("source") else None,
                    commands=commands if commands.exists() else None, static_root=args.native_static_root)
    else:
        init(work, runtime=args.runtime)

if __name__ == "__main__":
    main()
