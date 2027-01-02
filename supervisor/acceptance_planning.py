"""Read-only checks on proposed targets. Never coalesce approved identities."""
from pathlib import Path
import re
import sys

from supervisor import native_selection as ns, project_contract as cc


def coverage(rows):
    """Flag repeated scenarios and shared command examples for independent review."""
    seen, overlaps = {}, {}
    for row in rows:
        text = row["expected"]
        phrases = {" ".join(text.split())}
        phrases.update(re.findall(r"\bpython(?:\.exe)?\s+\S+\.py(?:\s+[\w.+-]+){0,8}?(?=\s+(?:and|prints?|runs?|exits?|returns?|produces?)\b|[,\x60]|$)", text))
        for phrase in sorted(phrases):
            key = (row["target_key"], phrase)
            prior = seen.setdefault(key, row["id"])
            if prior != row["id"]:
                overlaps.setdefault(row["id"], set()).add(prior)
    return {k: sorted(v) for k,v in overlaps.items()}


def limits(row):
    target = row["target"]
    if target["platform"] == "windows" and target.get("capability") in ("native", "desktop"):
        return dict(steps=24, inputs=19, switches=ns.account_switches(row["expected"]))
    if target["platform"] == "web" or target.get("capability") == "browser":
        return dict(actions=50)
    if target.get("capability") in ("local", "local_command", "cli", "component"):
        return dict(scenarios_per_criterion=1, commands=50, assertions=100, stateless_examples=32)
    return {}


def observer(root, kind):
    """Check installed host prerequisites without starting a provider or choosing a guest."""
    from native_qa import readiness, sandbox_setup, windows_source
    try:
        if kind == "local":
            if Path(sys.executable).resolve() != Path(sys.base_prefix) / "python.exe":
                return "No automatic Windows Python worker"
            windows_source.runtime_files(False)
            return "Windows AppContainer available for eligible Python source"
        selected = Path(cc.read_json(ns.selection_path(root))["root"]).resolve(strict=True)
        if kind == "static_web":
            readiness.verify(selected, kind)
            return ("Verified static browser registration. Only local assets may load. "
                    "Browser request events count local and attempted external requests "
                    "throughout navigation and interaction. External routes are blocked.")
        if kind in ("windows", "paired"):
            if sandbox_setup.preference(selected) == "sandbox":
                if kind == "paired" or not sandbox_setup.registration(selected):
                    return "Requested account or desktop capability unavailable on selected Sandbox"
                return "Registered Windows Sandbox"
            reg = readiness.verify(selected, "windows")
            if kind == "paired":
                fixture = ns.enrolled_profiles()
                if not fixture or fixture["parent"] != reg["template"]:
                    return "Matching two-account enrollment unavailable"
                child = Path(fixture["root"])
                paired = readiness.verify(child, "windows")
                if (sandbox_setup.preference(child) != "qemu" or not paired.get("managed_node")
                        or paired["template"] != fixture["template"]
                        or not windows_source.recipe("", paired["vm"]).get("profile_fixture")):
                    return "Two-account companion unavailable"
            if kind == "paired":
                return ("Verified Windows registration and paired enrollment. Eligible Python source supports "
                        "native launch, control input, exact screen readings, process exit, relaunch, two accounts "
                        "and supported per-user text file probes. QA checks source separately. Actual launch, "
                        "target availability and every effect still need independent evidence.")
            return "Verified Windows registration"
    except (KeyError, TypeError, OSError, ValueError, RuntimeError) as exc:
        return f"Unverified {kind} prerequisite ({type(exc).__name__})"
    return "Requires a matching reviewed observer"


def assess(root, contract, explicit=False):
    from supervisor.functional_qa import _oracle_methods
    rows = cc.required_criteria(contract)
    overlaps = coverage(rows)
    paired = not explicit and ns.needs_companion(contract, rows)
    capabilities, assessment = {}, {}
    for row in rows:
        methods = _oracle_methods(row)
        cost = limits(row)
        if explicit:
            kind = "explicit"
        elif "browser" in methods or "api" in methods:
            kind = "static_web"
        elif "native" in methods and row["target"]["platform"] == "windows":
            kind = "paired" if paired else "windows"
        elif "local_command" in methods or "component" in methods:
            kind = "local"
        else:
            kind = "other"
        if kind not in capabilities:
            capabilities[kind] = observer(root, kind)
        item = dict(observer=capabilities[kind], limits=cost)
        if kind == "local":
            item["exact_output_text"] = "Each listed string must match stdout, stderr or output file contents."
        if row["id"] in overlaps:
            item["check_overlap_with"] = overlaps[row["id"]]
        if not methods:
            item["gap"] = "No automatic method for target"
        # Keep this lower bound internal. It already includes the initial read
        # and each switch's exit, launch and read.
        if "switches" in cost and 1 + 3 * cost["switches"] > cost["steps"]:
            item["gap"] = "Connected journey exceeds the guest step limit"
        assessment[row["id"]] = item
    return assessment


def runtime_status(runtime):
    """Refresh once per assignment. Only Supervisor operates the test infrastructure."""
    from supervisor import qa_python, governance
    from supervisor.functional_qa import _oracle_methods
    from supervisor.sprint_runtime import engineering_python

    cfg, contract, binding = runtime.config, runtime.contract, runtime.binding
    status = {"checked_at": governance.utc(), "model_shell": "unverified"}
    worker = cfg.get("execution_worker")
    local = worker and contract["authority"]["local_execution"]

    def runner_status():
        import execution_readiness
        probe = execution_readiness.describe(cfg, force=True)["independent_runner"]
        return {k: probe[k] for k in ("status", "reason")}

    engineering = binding["department"] == "engineering"
    if engineering:
        if worker:
            status["engineering"] = runner_status() if local else dict(status="local execution disabled")
        elif engineering_python(cfg, "engineering"):
            # The pin requires this exact executable. Read its live version without
            # running a shell or resolving tools from the candidate's directory.
            status["engineering"] = dict(status="ready", interpreter="CPython",
                                         version=sys.version.split()[0], source="Supervisor process")
        else:
            status["engineering"] = dict(status="unavailable", reason="No automatic Python tool identified")
    if contract["project"]["qa_policy"] == "disabled":
        return dict(status, independent_qa="disabled")
    keys = {(k["criterion_id"], k["target_key"]) for k in binding["criterion_keys"]}
    rows = [r for r in cc.required_criteria(contract)
            if binding["department"] != "qa" or (r["id"], r["target_key"]) in keys]
    status["methods_by_criterion"] = {r["id"]: _oracle_methods(r) for r in rows}
    methods = {m for choices in status["methods_by_criterion"].values() for m in choices}
    status["limits"] = {r["id"]: cost for r in rows if (cost := limits(r))}
    checks = status["independent_qa"] = {}
    if methods.intersection({"component", "local_command"}):
        if local:
            checks["local"] = status["engineering"] if engineering else runner_status()
        elif hasattr(runtime, "_qa_python"):
            checks["local"] = dict(status="staged", detail="Isolated Python inventory verified")
        elif qa_python.supported(cfg, contract):
            checks["local"] = dict(status="eligible" if qa_python.available(runtime) else "needs_candidate",
                                   detail="Automatic isolated Python for eligible source")
        else:
            checks["local"] = dict(status="unavailable", detail="No automatic local worker")
    builds = (cfg.get("native_qa") or {}).get("builds", {})
    platforms = {r["target"]["platform"] for r in rows
                 if "native" in status["methods_by_criterion"][r["id"]]}
    if methods.intersection({"api", "browser"}):
        platforms.add("web")
    for platform in sorted(platforms):
        if platform in builds:
            checks[platform] = dict(status="configured", provider=builds[platform].get("provider", platform))
        elif platform in cfg.get("_registered_guests", ()):
            checks[platform] = dict(status="registered", detail="Needs a launchable candidate")
        else:
            checks[platform] = dict(status="unavailable", detail="No matching observer configured")
        if platform == "windows" and cfg.get("_windows_source_gap"):
            checks[platform]["detail"] = cfg["_windows_source_gap"]
    return status


def initial_absences(row, literals):
    if row["target"].get("capability") != "browser":
        return []
    text = row["expected"]
    # Scope new inverse wording to the opening state. A later removal is not an initial condition.
    opening = re.split(r"\b(?:then|after|click|select|activate|press|resetting|toggle)\b", text, maxsplit=1, flags=re.I)[0]
    initial = re.search(r"\b(?:initial\w*|fresh|on opening|on load|at first|open|starts?)\b", opening, re.I)
    if not initial:
        return []
    def absent(literal):
        quoted = r"(?<!\w)[\x60'\"]?" + re.escape(literal) + r"[\x60'\"]?(?!\w)"
        return (re.search(r"\b(?:no|without)\s+" + quoted, opening, re.I)
                or re.search(quoted + r"\s+(?:is\s+)?(?:absent|hidden|not visible|not shown)\b", opening, re.I))
    return [literal for literal in literals if absent(literal)]
