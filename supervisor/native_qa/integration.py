"""Optional native QA scheduling and read-only release verification."""
import json
import sqlite3
from contextlib import contextmanager
from pathlib import Path
import time

from . import contracts as c
from . import guest_jobs
from .manager import Manager
from .web import Compose
from .remote import Node
from .vm import VM
from .setup import host
from .build import Builds


class GuestReadinessError(RuntimeError):
    """A measured guest readiness probe did not pass."""

    def __init__(self, reason, *, prerequisite=False):
        super().__init__(reason)
        self.prerequisite = prerequisite


def readiness_receipt(detail, evidence):
    """Consume a successful measured observation only after checking its receipt."""
    detail = detail if isinstance(detail, dict) else {}
    rows = detail.get("results")
    receipt = None
    if isinstance(rows, list) and len(rows) == 1 and isinstance(rows[0], dict) and rows[0].get("operation") == "guest_test":
        receipt = rows[0].get("receipt")
    if detail.get("status") == "passed" and isinstance(receipt, dict) and receipt.get("completed") is True:
        return receipt
    diagnostics = detail.get("diagnostics") or {}
    reason = diagnostics.get("exception") if isinstance(diagnostics, dict) else None
    if not reason and isinstance(receipt, dict):
        reason = receipt.get("stderr")
    cleanup = detail.get("cleanup") or {}
    reason = str(reason or (cleanup.get("error") if isinstance(cleanup, dict) else None)
                 or "Missing or inconclusive guest observation")[-1000:]
    persistent = any(term in reason for term in ("isolation is not configured", "isolation probe failed", "password_file",
        "interactive guest display is not configured", "Interactive guest session unavailable",
        "Interactive restricted account desktop unavailable", "Interactive restricted account display unavailable"))
    raise GuestReadinessError("Live guest readiness probe failed: " + str(evidence) + " " + reason,
                              prerequisite=persistent)


def check_plan(check):
    return check.get("guest_job") or check["actions"]


def gate_identity(p):
    import hashlib
    root = Path(__file__).resolve().parent
    files = ("contracts.py", "manager.py", "build.py", "local_web.py", "guest_build.py", "mac_build.py", "locking.py", "web.py", "browser_runner.py", "vm.py", "remote.py",
             "mobile_node.py", "desktop_node.py", "node_server.py", "uia.ps1", "atspi.py",
             "setup.py", "enrollment.py", "Dockerfile.browser", "requirements-browser.txt", "appium/package-lock.json",
             "manifest.json", "integration.py", "guest_jobs.py", "guest_test.py", "qemu.py", "recovery.py", "logical.py", "media.py", "coordinator.py", "recovery_bridge.py", "archive_reader.py", "archive_worker.py", "filter_service.py", "bounded_nbd.py", "extent_budget.py", "write_quota.py", "key_media.py", "lease_budget.py")
    return c.digest([p, {name: hashlib.sha256((root / name).read_bytes()).hexdigest() for name in files}])


def policy(cfg):
    p = cfg.get("native_qa")
    if not p:
        return None
    if not isinstance(p, dict) or not isinstance(p.get("checks"), list):
        raise ValueError("Invalid native QA policy")
    if not p.get("install_root") or not isinstance(p.get("builds"), dict):
        raise ValueError("Native QA requires an installation root and approved build recipes")
    if p.get("desktop_scope"):
        from desktop_scope import check_platforms
        platforms = set(p["builds"]) | set(p.get("guest_acceptance", {}).values())
        platforms.update(c["platform"] for c in p["checks"])
        for values in p.get("required_platforms", {}).values():
            platforms.update(values)
        check_platforms(p["desktop_scope"], platforms)
    c.identifier(p["project"])
    for rid, platform in p.get("guest_acceptance", {}).items():
        if not isinstance(rid, str) or platform not in ("windows", "linux") or platform not in p["builds"]:
            raise ValueError("Guest acceptance requires a desktop build")
    seen = set()
    for check in p["checks"]:
        name = c.identifier(check["id"])
        if name in seen or check["platform"] not in c.PLATFORMS:
            raise ValueError("Duplicate or invalid native check")
        seen.add(name)
        if not check.get("requirements") or not check.get("paths"):
            raise ValueError("Native checks require approved requirements and paths")
        guest_jobs.plan(check["platform"], check_plan(check))
        if "recovery" in check:
            from . import recovery_bridge
            recovery_bridge.contract(check)
        fixture_contract(check)
        c.diagnostic_catalog(check)
        if check["platform"] not in p["builds"]:
            raise ValueError("Native check requires a build recipe")
    for rid, platforms in p.get("required_platforms", {}).items():
        if not isinstance(rid, str) or not isinstance(platforms, list) or any(x not in c.PLATFORMS for x in platforms):
            raise ValueError("Invalid required native platform coverage")
        if any(p.get("guest_acceptance", {}).get(rid) != platform and
               not any(rid in check["requirements"] and check["platform"] == platform
                       for check in p["checks"]) for platform in platforms):
            raise ValueError("Required native platform lacks an approved check")
    return p


def verify_guest_acceptance(cfg, root, candidate, rows, definitions):
    """Verify QA-selected observations against the installed candidate and policy."""
    p = policy(cfg)
    required = {rid: platform for rid, platform in p.get("guest_acceptance", {}).items()
                if rid in definitions}
    if len(rows) != len(required):
        return False
    seen = set()
    m = manager(root, p, readonly=True)
    for row in rows:
        if row.get("status") != "passed":
            return False
        request = row["request"]
        rid = request["requirement_id"]
        platform = required.get(rid)
        if not platform or rid in seen or request["check_id"] != "guest:" + platform:
            return False
        seen.add(rid)
        check, job = diagnostic_plan(p, request, definitions)
        identity = guest_identity(p, request, check, job)
        config = environment(p, check, candidate, root)
        if (row.get("status") != "passed" or row.get("test") != identity or
                not m.verify(row.get("evidence"), project=p["project"], platform=platform,
                             candidate=candidate, config=config, test_id=identity, actions=job)):
            return False
        if not approved_guest_job(p, rid, platform):
            intent = visual_intent(definitions[rid], allow_reordered=True)
            if not intent or not job.get("visual_actions"):
                return False
            detail = m.describe(row["evidence"])
            receipt = json.loads(Path(detail["artifact"]).read_text(encoding="utf-8"))["results"][0]["receipt"]
            visual = receipt.get("visual_results", [])
            if len(visual) != len(job["visual_actions"]) or intent[0] in str(visual[0].get("actual", "")):
                return False
            try:
                validate_guest_selection(request, {"candidate": candidate, "environment_ready": True,
                    "observer_isolation": "host_qmp", "inspection": {"screen": visual[0]["actual"]}},
                    definitions[rid], candidate)
            except (ValueError, KeyError, TypeError):
                return False
    return seen == set(required)


def manager(root, p, readonly=False):
    location = Path(root) / "native-qa"
    providers = {}
    if not readonly:
        registered = capabilities(p)
        if p["builds"].get("web", {}).get("deployment", {}).get("kind") == "static_web":
            if "static_web" in registered:
                from .local_web import LocalWeb
                providers["web"] = LocalWeb(location / "local-web")
        elif "web" in registered:
            providers["web"] = Compose(location / "compose")
        for platform in ("android", "ios"):
            if (platform in registered and platform in p.get("nodes", {})
                    and registered[platform].get("endpoint") == c.digest(p["nodes"][platform])):
                providers[platform] = Node(p["nodes"][platform], platform)
        if host() in ("windows", "linux"):
            for platform in ("windows", "linux"):
                if platform in registered and (not p.get("desktop_scope") or
                        platform == p["desktop_scope"]["target"]):
                    from .vm import backend_for
                    recipe = p["builds"].get(platform, {}).get("deployment", {}).get("config", {}).get("vm", {})
                    backend = backend_for(recipe)
                    providers[platform] = VM(location / "vms", platform, backend)
    return Manager(location, providers, p.get("max_active", 2), p.get("max_memory_mb", 8192), readonly)


def capabilities(p):
    try:
        from .setup import registered_capabilities
        return registered_capabilities(Path(p["install_root"]))
    except (OSError, ValueError):
        return {}


def check_capability(p, check):
    planned = check.get("guest_job")
    if isinstance(planned, dict) and not planned.get("probe") and not planned.get("visual_actions"):
        raise ValueError("Product guest acceptance requires an isolated background candidate probe")
    registered = capabilities(p)
    platform = check["platform"]
    static = platform == "web" and p["builds"][platform]["deployment"].get("kind") == "static_web"
    if static:
        from .local_web import validate_runtime
        if registered.get("static_web", {}).get("runtime") != p["builds"][platform]["deployment"]["runtime"]:
            raise ValueError("Local browser runtime is not smoke-checked")
        validate_runtime(p["builds"][platform]["deployment"]["runtime"])
        return registered["static_web"]
    if platform not in registered:
        raise ValueError("Native platform is not health-checked: " + platform)
    if platform == "web" and p["builds"][platform]["deployment"]["browser_image"] != registered[platform]["image"]:
        raise ValueError("Browser image differs from registered smoke-checked image")
    if platform in ("android", "ios") and registered[platform].get("endpoint") != c.digest(p.get("nodes", {}).get(platform)):
        raise ValueError("Native node differs from registered smoke-checked endpoint")
    if platform in ("windows", "linux"):
        vm = p["builds"][platform]["deployment"]["config"]["vm"]
        if registered[platform].get("template") != c.digest(vm):
            raise ValueError("Desktop template differs from registered smoke-checked template")
    return registered[platform]


def desktop_resource_paths(recipe):
    paths = []
    for vm in (recipe.get("deployment", {}).get("config", {}).get("vm"),
               recipe.get("guest_build", {}).get("vm")):
        if not vm:
            continue
        paths.append(Path(vm["disk"]))
        paths.extend(Path(vm["guest"][key]) for key in ("ca", "cert", "key"))
        if vm.get("qemu"):
            import os
            suffix = ".exe" if os.name == "nt" else ""
            paths.extend(Path(vm["qemu"]["root"]) / (name + suffix)
                         for name in ("qemu-system-x86_64", "qemu-img"))
    return paths


def guest_application_executable(p, platform):
    """Resolve the approved executable, including the verified enrolled smoke app."""
    from .enrollment import validate_app
    deploy = p["builds"][platform]["deployment"]["config"]
    if deploy.get("node_app") is not None:
        return validate_app(platform, deploy["node_app"])["executable"]
    from .setup import select_registration
    registration = select_registration(p["install_root"], platform)
    store = Manager(Path(p["install_root"]) / "smoke", {}, readonly=True)
    evidence = registration["smoke"]
    observed = store.evidence_config(evidence)
    if (observed and p["project"] == registration["project"] and
            all(deploy.get(k) == observed.get(k) for k in ("app", "template"))):
        app = observed.get("node_app")
        # The built-in enrollment fixture predates explicit application metadata.
        # Accept its known descriptor only if the real deployment receipt binds it.
        if app is None and p["project"] == "setup" and deploy.get("app") == "fixture":
            app = ({"extension": "exe", "executable": "fixture.exe", "install_args": ["--install", "{install}"]}
                   if platform == "windows" else {"extension": "AppImage", "executable": "application"})
        if app:
            detail = json.loads(Path(store.describe(evidence)["artifact"]).read_text(encoding="utf-8"))
            if detail.get("deployment", {}).get("app") == c.digest(validate_app(platform, app)):
                return app["executable"]
    raise ValueError("Approved desktop guest acceptance requires executable metadata in deployment.config.node_app")


def desktop_recipe_ready(p, platform):
    registration = check_capability(p, {"platform": platform})
    if registration.get("verified") is not True:
        raise ValueError("Desktop provider smoke verification is missing: " + platform)
    recipe = p["builds"][platform]
    if platform in p.get("guest_acceptance", {}).values():
        guest_application_executable(p, platform)
    if recipe.get("deployment", {}).get("kind") != platform:
        raise ValueError("Approved project deployment differs from " + platform)
    for path in dict.fromkeys(desktop_resource_paths(recipe)):
        if not path.is_file():
            raise ValueError("Approved desktop VM, toolchain or enrollment file is missing: " + path.name)
    guest = recipe.get("guest_build")
    if guest:
        if guest.get("platform") != platform or not guest.get("name") or not guest.get("vm"):
            raise ValueError("Approved guest build VM or named contract is missing")
        contract = guest.get("contract") or {}
        if not all(contract.get(key) for key in ("command", "output", "toolchain_command", "toolchain")):
            raise ValueError("Approved guest build command, output or pinned toolchain is missing")
    return registration


def guest_role_key(p, platform, registration=None):
    from .setup import restricted_job
    if registration is None:
        registration = capabilities(p).get(platform, {})
    recipe = p["builds"][platform]
    vm = recipe["deployment"]["config"]["vm"]
    paths = desktop_resource_paths({"deployment": recipe["deployment"]})
    stamps = []
    for path in paths:
        try:
            info = path.stat()
            stamps.append([str(path), info.st_size, info.st_mtime_ns])
        except OSError:
            stamps.append([str(path), None])
    return c.digest([vm, registration.get("smoke"), registration.get("guest_job"),
                     restricted_job(platform), stamps])


def guest_role_record(root, p, platform, *, key=None):
    path = Path(root) / "native-qa" / ("guest-role-" + platform + ".json")
    try:
        record = json.loads(path.read_text(encoding="utf-8"))
        if record.get("key") == (key if key is not None else guest_role_key(p, platform)):
            if record.get("status") == "passed":
                from .setup import restricted_job
                location = (Path(p["install_root"]) / "smoke" if record.get("store") == "registration"
                            else Path(root) / "native-qa")
                store = Manager(location, {}, readonly=True)
                config = store.evidence_config(record["evidence"])
                job = restricted_job(platform)
                test = c.digest(["restricted-job-readiness", platform, job])
                if (not config or c.digest(config["vm"]) != c.digest(p["builds"][platform]["deployment"]["config"]["vm"])
                        or not store.verify(record["evidence"], project="setup", platform=platform,
                                           candidate=config["candidate"], config=config, test_id=test, actions=job)):
                    return None
            return record
    except (OSError, ValueError, KeyError, TypeError, sqlite3.Error):
        pass
    return None


def guest_role_reason(cfg, p, platform):
    if not cfg.get("state_dir"):
        return None
    record = guest_role_record(cfg["state_dir"], p, platform)
    if not record:
        return "Restricted interactive guest job readiness is unverified for the approved " + platform + " QA template"
    if record.get("status") != "passed":
        return record.get("reason") or "Restricted interactive guest job readiness is unavailable"
    return None


def preflight_guest_roles(cfg, root, stop=lambda: False):
    """Measure the selected QA role before spending an engineering or QA model call."""
    from .setup import restricted_job_probe, restricted_job
    import governance as gov
    p = policy(cfg)
    if not p:
        return
    platforms = set(p.get("guest_acceptance", {}).values()) | {
        check["platform"] for check in p["checks"] if check.get("guest_job")}
    for platform in sorted(platforms):
        if stop():
            return
        try:
            registration = desktop_recipe_ready(p, platform)
            key = guest_role_key(p, platform, registration)
        except (ValueError, KeyError, TypeError, OSError):
            continue
        previous_record = guest_role_record(root, p, platform, key=key)
        if previous_record:
            if (previous_record.get("status") == "passed" or previous_record.get("persistent")
                    or previous_record.get("retry_after", 0) > time.time()):
                continue
        path = Path(root) / "native-qa" / ("guest-role-" + platform + ".json")
        record = {"key": key, "status": "inconclusive"}
        try:
            # Reuse the authenticated fixture smoke without writing to its installation.
            store = Manager(Path(p["install_root"]) / "smoke", {}, readonly=True)
            smoke = registration["smoke"]
            config = store.evidence_config(smoke)
            detail = store.describe(smoke)
            if (not config or detail["status"] != "passed" or detail["candidate"] != config["candidate"]
                    or detail.get("cleanup", {}).get("status") != "passed"
                    or c.digest(config["vm"]) != registration["template"]):
                raise ValueError("Registered desktop fixture smoke evidence differs")
            previous = registration.get("guest_job") or {}
            job = restricted_job(platform)
            if previous.get("status") == "passed" and previous.get("job") == c.digest(job):
                test = c.digest(["restricted-job-readiness", platform, job])
                if not store.verify(previous["evidence"], project="setup", platform=platform,
                        candidate=config["candidate"], config=config, test_id=test, actions=job):
                    raise ValueError("Registered restricted guest role evidence differs")
                record.update(previous)
                record["store"] = "registration"
            else:
                record.update(restricted_job_probe(manager(root, p), platform, config, stop))
                record["store"] = "project"
        except Exception as exc:
            record["reason"] = "Restricted guest job preflight unavailable: " + str(exc)[:1000]
        # The project manager owns every preflight lease as well as candidate leases.
        if record.get("store") == "project" or record.get("reason"):
            errors = manager(root, p).recover()
            if errors:
                raise RuntimeError("Restricted guest readiness lease cleanup requires reconciliation")
        if not stop():
            if record.get("status") != "passed":
                attempts = (previous_record or {}).get("attempts", 0) + 1
                reason = record.get("reason", "")
                record.update(attempts=attempts, retry_after=time.time() + min(300, 15 * 2 ** min(attempts, 5)),
                              persistent=any(term in reason for term in ("isolation is not configured",
                                                "template differs", "fixture smoke evidence differs")))
            gov.atomic(path, record)
            print(platform + " restricted guest job readiness: " + record["status"] +
                  (" (" + record["reason"] + ")" if record.get("reason") else ""), flush=True)


def environment(p, check, candidate, root, source=None, files=None, stop=lambda: False):
    check_capability(p, check)
    return Builds(root).resolve(candidate, p["builds"][check["platform"]], source, files, stop)


@contextmanager
def readiness_observation(root, p, platform, candidate, config, job, stop):
    """Keep the exact diagnostic lease ready for the selected acceptance job."""
    m = manager(root, p)
    lease = m.acquire(p["project"], platform, candidate, config, 2048, 3600)
    try:
        identity = c.digest(["environment-readiness", candidate, config, job])
        evidence = m.execute(lease, identity, job, keep=True, stop=stop, purpose="diagnostic")
        detail = json.loads(Path(m.describe(evidence)["artifact"]).read_text(encoding="utf-8"))
        yield m, lease, evidence, detail, readiness_receipt(detail, evidence)
    except BaseException:
        try:
            m.close(lease)
        except Exception:
            m.recover()
        raise
    finally:
        m.unlock(lease)


def prepare_guest_environment(cfg, root, candidate, requirement, platform, source, files, stop=lambda: False):
    """Launch the candidate and report the available observation capabilities.

    The ready lease is deliberately left open for the selected acceptance job.
    This is a readiness observation, not product acceptance evidence.
    """
    if platform not in ("linux", "windows"):
        raise ValueError("Live desktop environment probing is unavailable for " + platform)
    p = policy(cfg)
    check = {"id": "ENVIRONMENT-" + c.digest([requirement, candidate])[:12],
             "platform": platform, "requirements": [requirement], "paths": [], "actions": []}
    executable = guest_application_executable(p, platform)
    config = environment(p, check, candidate, root, source, files, stop)
    from .vm import backend_for
    if host() == "windows" and backend_for(config["vm"]) == "qemu":
        # QMP/OCR observes the candidate from the host without weakening the
        # guest's cross-identity desktop boundary. This is diagnostic readiness.
        observation = {"stream": "stdout", "operator": "not_equal", "expected": ""}
        job = {"files": [], "argv": [], "mode": "interactive", "timeout": 45,
               "observation": observation, "visual_actions": [
                   {"operation": "assert", "selector": "screen", "operator": "not_equal", "expected": ""}]}
        with readiness_observation(root, p, platform, candidate, config, job, stop) as (m, lease_id, evidence, detail, receipt):
            if receipt.get("observer_isolation") != "host_qmp":
                raise GuestReadinessError("Host visual readiness receipt lacks independent host observation")
            row = receipt["visual_results"][-1]
            # Application launch is asynchronous. Retain a fresh observation of
            # the same owned desktop after the initial diagnostic capture.
            deadline = time.monotonic() + 8
            screen = {"actual": receipt["stdout"], "screenshot_sha256": row["screenshot_sha256"],
                      "screenshot_path": row["screenshot_path"]}
            while time.monotonic() < deadline:
                if stop() or m.lease(lease_id)["cancelled"]:
                    raise RuntimeError("Guest environment observation cancelled")
                time.sleep(1)
                screen = m.providers[platform].execute(m.lease(lease_id), {"operation": "state", "selector": "screen"})
                from .build import sha
                if (screen.get("passed") is not True or
                        sha(Path(screen["screenshot_path"])) != screen["screenshot_sha256"]):
                    raise GuestReadinessError("Host visual readiness screenshot differs")
                if screen["actual"] != receipt["stdout"]:
                    break
            report = {"environment_ready": True, "candidate": candidate, "platform": platform,
                      "lease": lease_id, "evidence": evidence, "observed_at": time.time(),
                      "launch": {"observed": "restricted candidate launch passed", "executable": executable},
                      "inspection": {"tool": "host QMP OCR", "observed": True,
                                     "screen": screen["actual"], "screenshot_sha256": screen["screenshot_sha256"],
                                     "screenshot_path": screen["screenshot_path"]},
                      "input": {"tool": "host QMP visible text input", "available": True,
                                "observed": False, "methods": ["click", "type"]},
                      "observer_isolation": "host_qmp",
                      "unavailable": ["cross-identity in-guest interactive accessibility observer"]}
            return report, lease_id
    probe = r'''import json,os,signal,subprocess,sys,time
app=sys.argv[1]
env=dict(os.environ,GTK_MODULES="gail:atk-bridge",NO_AT_BRIDGE="0")
p=subprocess.Popen([app,"--appimage-extract-and-run"],env=env,stdout=subprocess.DEVNULL,
                   stderr=subprocess.PIPE,start_new_session=True)
try:
 try: import pyatspi
 except ImportError: pyatspi=None
 deadline=time.monotonic()+20
 rows=[]; editable=None; error=None
 while pyatspi is not None and p.poll() is None and time.monotonic()<deadline:
  rows=[]; editable=None
  try:
   desktop=pyatspi.Registry.getDesktop(0)
   def walk(node,depth=0):
    global editable
    if depth>12 or len(rows)>300: return
    name=node.name or ""; role=node.getRoleName()
    interfaces=[]
    for iface,method in (("action","queryAction"),("editable_text","queryEditableText"),("text","queryText")):
     try: getattr(node,method)(); interfaces.append(iface)
     except Exception: pass
    rows.append({"name":name,"role":role,"interfaces":interfaces})
    if editable is None and "editable_text" in interfaces: editable=node
    for child in node: walk(child,depth+1)
   for child in desktop:
    try: owned=os.getpgid(child.get_process_id())==p.pid
    except (ProcessLookupError,PermissionError,TypeError,AttributeError): owned=False
    if owned: walk(child)
   if rows: break
  except Exception as exc: error=str(exc)
  time.sleep(.25)
 inspected=bool(rows)
 input_result={"available":False,"method":"queryEditableText().setTextContents"}
 if editable is not None:
  try:
   iface=editable.queryEditableText(); before=iface.getText(0,-1); iface.setTextContents(before)
   after=editable.queryEditableText().getText(0,-1)
   input_result.update(available=(before==after),before=before,after=after,control=editable.name)
  except Exception as exc: input_result["error"]=str(exc)
 report={"environment_ready":True,
  "launch":{"argv":[app,"--appimage-extract-and-run"],"observed":"process started","exit_code":p.poll()},
  "inspection":{"tool":"pyatspi","observed":inspected,"controls":rows},
  "input":{"tool":"pyatspi queryEditableText","observed":input_result},
  "unavailable":([] if inspected else ["AT-SPI controls unavailable: "+str(error)]+([] if pyatspi else ["pyatspi unavailable"]))
                +([] if input_result["available"] else ["editable text input: no editable control or same-value write failed"])}
 print(json.dumps(report,ensure_ascii=False))
 if not report["environment_ready"]: sys.exit(2)
finally:
 try: os.killpg(p.pid,signal.SIGTERM)
 except ProcessLookupError: pass
 try: p.wait(timeout=3)
 except subprocess.TimeoutExpired:
  try: os.killpg(p.pid,signal.SIGKILL)
  except ProcessLookupError: pass
  p.wait(timeout=3)
'''
    argv = ["dbus-run-session", "--", "{python}", "{job}/probe.py", "{app}/" + executable]
    if platform == "windows":
        probe = r'''import json,os,subprocess,sys
app=sys.argv[1]
p=subprocess.Popen([app],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
script=r"""
$ErrorActionPreference='Stop'
Add-Type -AssemblyName UIAutomationClient
Add-Type -AssemblyName UIAutomationTypes
$condition=New-Object System.Windows.Automation.PropertyCondition(
 [System.Windows.Automation.AutomationElement]::ProcessIdProperty,[int]$env:SQA_PROBE_PID)
$until=(Get-Date).AddSeconds(20)
do {
 $nodes=[System.Windows.Automation.AutomationElement]::RootElement.FindAll(
  [System.Windows.Automation.TreeScope]::Descendants,$condition)
 if ($nodes.Count -eq 0) { Start-Sleep -Milliseconds 250 }
} while ($nodes.Count -eq 0 -and (Get-Date) -lt $until -and (Get-Process -Id $env:SQA_PROBE_PID -ErrorAction SilentlyContinue))
$rows=@(); $inputResult=@{available=$false; method='ValuePattern.SetValue'}
foreach ($node in $nodes) {
 $rows+=@{name=$node.Current.Name; role=$node.Current.ControlType.ProgrammaticName}
 $pattern=$null
 if (-not $inputResult.available -and $node.TryGetCurrentPattern(
  [System.Windows.Automation.ValuePattern]::Pattern,[ref]$pattern) -and -not $pattern.Current.IsReadOnly) {
  try {
   $before=$pattern.Current.Value; $pattern.SetValue($before); $after=$pattern.Current.Value
   $inputResult=@{available=($before -eq $after); method='ValuePattern.SetValue'; before=$before; after=$after}
  } catch { $inputResult.error=$_.Exception.Message }
 }
}
@{environment_ready=$true;
 launch=@{observed='process started'}; inspection=@{tool='UI Automation'; controls=$rows; observed=($rows.Count -gt 0)};
 input=$inputResult; unavailable=@()} | ConvertTo-Json -Depth 8 -Compress
"""
try:
 result=subprocess.run(["powershell","-NoProfile","-NonInteractive","-Command",script],
  env=dict(os.environ,SQA_PROBE_PID=str(p.pid)),capture_output=True,text=True,timeout=30)
 if result.returncode:
  report={'environment_ready':True,'launch':{'observed':'process started'},'inspection':{'observed':False,'error':result.stderr[-1000:]},'input':{'available':False},'unavailable':['UI Automation inspection']}
 else:
  report=json.loads(result.stdout.strip().splitlines()[-1])
 report['launch'].update(argv=[app],exit_code=p.poll())
 if not report['input'].get('available'): report['unavailable'].append('Writable UI Automation value pattern')
 if not report['inspection'].get('observed'): report['unavailable'].append('UI Automation controls')
 print(json.dumps(report)); sys.exit(0 if report['environment_ready'] else 2)
finally:
 if p.poll() is None:
  subprocess.run(['taskkill','/PID',str(p.pid),'/T','/F'],capture_output=True,timeout=10)
  p.wait(timeout=5)
'''
        argv = ["{python}", "{job}/probe.py", "{app}/" + executable]
    job = {"files": [{"path": "probe.py", "content": probe}],
           "argv": argv,
           "mode": "interactive", "timeout": 45,
           "observation": {"stream": "stdout", "operator": "contains", "expected": '"environment_ready": true'}}
    # This probe inspects the installed candidate; its build receipt already
    # binds the source. Transferring the editable tree adds no observation.
    with readiness_observation(root, p, platform, candidate, config, job, stop) as (_, lease_id, evidence, detail, receipt):
        # AT-SPI may print its registry startup banner to stdout.
        try:
            report = json.loads(receipt["stdout"].splitlines()[-1])
            if not isinstance(report, dict) or report.get("environment_ready") is not True:
                raise ValueError("Missing readiness observation")
        except (ValueError, KeyError, IndexError, AttributeError, TypeError) as exc:
            raise GuestReadinessError("Live guest readiness probe failed: " + str(evidence)
                                      + " Invalid readiness observation") from exc
        report.update(candidate=candidate, platform=platform, lease=lease_id,
                      evidence=evidence, observed_at=detail["finished"])
        return report, lease_id


@contextmanager
def guest_environments(cfg, root, candidate, requirements, source, files, stop):
    """Keep each verified guest alive through selection; close it on every exit."""
    reports, leases = {}, {}
    store = manager(root, policy(cfg))
    try:
        for requirement, platform in requirements.items():
            if platform not in leases:
                reports[platform], leases[platform] = prepare_guest_environment(
                    cfg, root, candidate, requirement, platform, source, files, stop)
                if not store.lock(leases[platform]):
                    raise RuntimeError("Could not retain the verified guest lease")
        yield reports, leases
    finally:
        for lease in leases.values():
            try:
                if store.lease(lease)["state"] == "ready":
                    store.close(lease)
            except Exception:
                store.recover()
            finally:
                store.unlock(lease)


def test_identity(p, check):
    return c.digest([gate_identity(p), check])


def fixture_contract(check):
    """Reviewed mutable fixture and reset requirements."""
    state = check.get("fixture_state")
    if state is None:
        return None
    if (not isinstance(state, dict) or set(state) != {"version", "paths", "reset"}
            or not isinstance(state["version"], str) or not state["version"].strip()
            or state["reset"] not in ("fresh", "web_context", "recreate_services", "app_data")
            or state["reset"] in ("web_context", "recreate_services") and check["platform"] != "web"
            or state["reset"] == "app_data" and check["platform"] not in ("android", "ios")
            or not isinstance(state["paths"], list) or any(
                not isinstance(p, str) or not p or "\\" in p or ":" in p or p.startswith("/")
                or ".." in p.split("/") or any(x in p for x in "*?[]") for p in state["paths"])):
        raise ValueError("Invalid native fixture state contract")
    return state


def applicable_checks(p, definitions=None):
    """A mixed journey is usable only when all its requirements are applicable."""
    return [check for check in p["checks"] if definitions is None
            or set(check["requirements"]) <= set(definitions)]


def diagnostic_catalog(p, allowed, root=None):
    registered = capabilities(p)
    static = p["builds"].get("web", {}).get("deployment", {}).get("kind") == "static_web"
    def ready(platform):
        return ("static_web" if platform == "web" and static else platform) in registered
    def guest_ready(platform):
        if platform not in ("windows", "linux") or platform not in p["builds"] or not ready(platform):
            return False
        if root:
            return (guest_role_record(root, p, platform) or {}).get("status") == "passed"
        return registered.get(platform, {}).get("guest_job", {}).get("status") == "passed"
    guest_platforms = [platform for platform in ("windows", "linux") if guest_ready(platform)]
    return {"max_requests": min(2, p.get("max_diagnostics", 2)),
            "guest_platforms": guest_platforms,
            "capabilities": sorted(registered),
            "criteria": {r: entry.get("text", "") for r, entry in allowed.items()} if isinstance(allowed, dict) else {},
            "checks": [{"id": x["id"], "platform": x["platform"], "requirements": x["requirements"],
                        "ready": ready(x["platform"]), "actions": x.get("actions", []),
                        "guest_job_available": x["platform"] in guest_platforms,
                        "guest_job": x.get("guest_job"),
                        "diagnostic_actions": x.get("diagnostic_actions", []),
                        "diagnostic_assertions": x.get("diagnostic_assertions", {})}
                       for x in applicable_checks(p, allowed)]}


def visual_intent(definition, *, allow_reordered=False):
    """Recognize a complete, explicit transition criterion."""
    import re
    text = definition.get("text", "") if isinstance(definition, dict) else str(definition)
    try:
        import json
        structured = json.loads(text)
        if isinstance(structured, dict):
            text = structured.get("description", "")
    except (ValueError, TypeError):
        pass
    match = re.fullmatch(
        r"(?:The [A-Za-z][A-Za-z0-9 _-]{0,80} )?(?:displays|shows|reads) "
        r"([A-Za-z][A-Za-z0-9_-]{0,60}) after (?:clicking|pressing|selecting) "
        r"([A-Za-z][A-Za-z0-9_-]{0,60})[.!]?", text.strip(), re.IGNORECASE)
    if match:
        return match.groups()
    if allow_reordered:
        match = re.fullmatch(
            r"After (?:clicking|pressing|selecting) ([A-Za-z][A-Za-z0-9_-]{0,60}), "
            r"(?:the [A-Za-z][A-Za-z0-9 _-]{0,80} )?(?:displays|shows|reads) "
            r"([A-Za-z][A-Za-z0-9_-]{0,60})[.!]?", text.strip(), re.IGNORECASE)
        if match:
            control, expected = match.groups()
            return expected, control
    return None


def validate_guest_selection(request, report, definition, candidate, approved_job=None):
    """Check a visual proposal against the fresh screen and approved criterion."""
    if report.get("candidate") != candidate or report.get("environment_ready") is not True:
        raise ValueError("Guest selection lacks a current candidate observation")
    job = request["job"]
    guest_jobs.validate(job)
    if approved_job is not None:
        if job != approved_job or (job.get("visual_actions") and report.get("observer_isolation") != "host_qmp"):
            raise ValueError("Guest selection differs from the approved job")
        return
    if not job.get("visual_actions"):
        raise ValueError("Guest probe requires an approved job")
    if report.get("observer_isolation") != "host_qmp":
        raise ValueError("Visual selection requires host observation")
    screen = report.get("inspection", {}).get("screen", "").casefold()
    intent = visual_intent(definition, allow_reordered=True)
    if not intent:
        raise ValueError("Visual selection requires a complete approved observation intent")
    expected, control = intent
    actions = job["visual_actions"]
    import re
    def occurrences(value):
        return len(re.findall(r"(?<!\w)" + re.escape(value.casefold()) + r"(?!\w)", screen))
    first = {"operation": "assert", "selector": "screen", "operator": "contains", "expected": control}
    click = {"operation": "click", "selector": control}
    final = {"operation": "assert", "selector": "screen", "operator": "contains", "expected": expected}
    if (actions != [first, click, final] or occurrences(control) != 1
            or expected.casefold() in screen):
        raise ValueError("Visual selection must exercise the approved control and a new required result")


def approved_guest_job(policy, requirement, platform):
    matches = [check["guest_job"] for check in policy.get("checks", [])
               if check.get("platform") == platform and requirement in check.get("requirements", [])
               and check.get("guest_job")]
    if len(matches) > 1:
        raise ValueError("Ambiguous approved guest jobs")
    return matches[0] if matches else None


def guest_identity(p, request, check, job):
    """Use the declared check identity only for its exact single-criterion job."""
    rid = request["requirement_id"]
    platform = request["check_id"].removeprefix("guest:")
    matches = [item for item in p["checks"] if item["platform"] == platform
               and item["requirements"] == [rid] and item.get("guest_job") == job]
    if request["check_id"].startswith("guest:") and len(matches) == 1:
        return test_identity(p, matches[0])
    return c.digest(["diagnostic", test_identity(p, check), job])


def visual_selection_option(definition, report, candidate):
    """Offer a bounded proposal for independent selection from current facts."""
    intent = visual_intent(definition, allow_reordered=True)
    if not intent:
        return None
    expected, control = intent
    job = {"files": [], "argv": [], "probe": [], "mode": "interactive", "timeout": 45,
           "observation": {"stream": "stdout", "operator": "contains", "expected": expected},
           "visual_actions": [
               {"operation": "assert", "selector": "screen", "operator": "contains", "expected": control},
               {"operation": "click", "selector": control},
               {"operation": "assert", "selector": "screen", "operator": "contains", "expected": expected}]}
    try:
        validate_guest_selection({"job": job}, report, definition, candidate)
    except ValueError:
        return None
    return job


def select_declared_guest(p, required, reports, candidate, definitions=None):
    """Select only an unambiguous, already approved typed guest job."""
    requests = []
    for rid, platform in sorted(required.items()):
        report = reports.get(platform, {})
        matches = [check for check in p.get("checks", [])
                   if check.get("platform") == platform and rid in check.get("requirements", [])
                   and check.get("guest_job")]
        if report.get("candidate") != candidate or report.get("environment_ready") is not True:
            return None
        if len(matches) == 1:
            job = matches[0]["guest_job"]
        elif matches:
            return None
        else:
            # Only this explicit criterion form supplies both the action and
            # result. Other language requires independent model judgment.
            import re
            import json
            definition = (definitions or {}).get(rid, {})
            text = definition.get("text", "") if isinstance(definition, dict) else str(definition)
            try:
                structured = json.loads(text)
                if isinstance(structured, dict):
                    text = structured.get("description", "")
            except (ValueError, TypeError):
                pass
            intent = visual_intent(definition)
            if not intent or report.get("observer_isolation") != "host_qmp":
                return None
            expected, control = intent
            job = {"files": [], "argv": [], "mode": "interactive", "timeout": 45,
                   "observation": {"stream": "stdout", "operator": "contains", "expected": expected},
                   "visual_actions": [
                       {"operation": "assert", "selector": "screen", "operator": "contains", "expected": control},
                       {"operation": "click", "selector": control},
                       {"operation": "assert", "selector": "screen", "operator": "contains", "expected": expected}]}
            try:
                validate_guest_selection({"job": job}, report, definition, candidate)
            except ValueError:
                return None
        if job.get("visual_actions"):
            screen = report.get("inspection", {}).get("screen", "").casefold()
            if report.get("observer_isolation") != "host_qmp" or not screen:
                return None
            clicks = [a["selector"] for a in job["visual_actions"] if a["operation"] == "click"]
            if any(screen.count(selector.casefold()) != 1 for selector in clicks):
                return None
        request = {"requirement_id": rid, "check_id": "guest:" + platform,
                   "reason": "Approved typed guest observation with current enrolled environment", "job": job}
        diagnostic_plan(p, request, required)
        requests.append(request)
    return requests or None


def diagnostic_plan(p, request, allowed):
    """Compile a bounded journey from the reviewed action and observation catalog."""
    if "job" in request and request.get("check_id", "").startswith("guest:"):
        platform = request["check_id"].split(":", 1)[1]
        rid = request["requirement_id"]
        if (platform not in ("windows", "linux") or platform not in p["builds"]
                or rid not in allowed or not request["reason"].strip()):
            raise ValueError("Guest diagnostic outside approved scope")
        check = {"id": "GUEST-" + c.digest([rid, platform])[:16], "platform": platform,
                 "requirements": [rid], "paths": sorted({path for existing in p["checks"]
                     if rid in existing["requirements"] for path in existing["paths"]}), "actions": []}
        return check, guest_jobs.session_job(platform, request["job"])
    check = next((x for x in applicable_checks(p, allowed) if x["id"] == request["check_id"]), None)
    if (not check or request["requirement_id"] not in check["requirements"]
            or not request["reason"].strip()):
        raise ValueError("Native diagnostic outside approved scope")
    if "job" in request:
        job = guest_jobs.session_job(check["platform"], request["job"])
        return check, job
    steps = request["steps"]
    if not isinstance(steps, list) or len(steps) > 12:
        raise ValueError("Native diagnostic action budget exceeded")
    platform = check["platform"]
    approved = check.get("actions", []) + check.get("diagnostic_actions", [])
    assertions = list(check.get("diagnostic_assertions", {}).get(request["requirement_id"], []))
    if len(check["requirements"]) == 1:
        assertions += [a for a in check.get("actions", []) if a["operation"] == "assert"]
    actions = []
    explicit_assertion = False
    for index, step in enumerate(steps):
        op = step["operation"]
        selector = "" if step["selector"] == "-" else step["selector"]
        value = "" if step["value"] == "-" and op != "type" else step["value"]
        operators = {"assert": "equal", "assert_contains": "contains", "assert_not_equal": "not_equal"}
        if op in operators:
            match = next((a for a in assertions if a["selector"] == selector and a["expected"] == value
                          and a["operator"] == operators[op]), None)
            if index != len(steps) - 1 or not match:
                raise ValueError("Native diagnostic assertion outside reviewed criterion")
            actions.append(c.action(platform, match))
            explicit_assertion = True
            continue
        if op == "state" and selector and not value and any(a.get("selector") == selector for a in approved):
            actions.append(c.action(platform, {"operation": "state", "selector": selector}))
            continue
        match = next((a for a in approved if a["operation"] == op and op not in ("assert", "restart")
                      and a.get("selector", a.get("path", a.get("app", ""))) == selector
                      and a.get("text", a.get("direction", a.get("method", a.get("service", "")))) == value), None)
        if not match:
            raise ValueError("Native diagnostic action outside reviewed scope")
        actions.append(c.action(platform, match))
    if not explicit_assertion:
        if not assertions:
            raise ValueError("A reviewed requirement observation is required")
        actions.append(c.action(platform, assertions[-1]))
    return check, c.plan(platform, actions)


def diagnose(cfg, root, candidate, requests, allowed, source, files, stop, purpose="diagnostic",
             prepared_leases=None, retain_on_miss=False):
    p = policy(cfg)
    limit = len(p.get("guest_acceptance", {})) if purpose == "verification" else min(2, p.get("max_diagnostics", 2))
    if not isinstance(requests, list) or len(requests) > limit:
        raise ValueError("Native diagnostic request budget exceeded")
    rows = []
    available_leases = dict(prepared_leases or {})
    for request in requests:
        check, actions = diagnostic_plan(p, request, allowed)
        identity = guest_identity(p, request, check, actions)
        # A verification consumes its prepared lease. Later requests on the
        # same platform must acquire a fresh lease.
        prepared_lease = available_leases.pop(request["check_id"].split(":", 1)[-1], None)
        row = run_review(cfg, root, candidate, stop=stop, final=True, only=check["id"],
                         source=source, files=files, purpose=purpose, check_override=check,
                         diagnostic=(identity, actions), prepared_lease=prepared_lease,
                         preserve_leases=tuple((prepared_leases or {}).values()),
                         retain_on_miss=retain_on_miss)[0]
        row.update(check=check["id"], requirement=request["requirement_id"], test=identity,
                   temporary=purpose == "diagnostic", request=request, observations=[])
        if row.get("evidence"):
            detail = json.loads((Path(root) / "native-qa" / (row["evidence"] + ".json")).read_text(encoding="utf-8"))
            row["observations"] = detail["results"]
        rows.append(row)
    return rows


def diagnostic_replay(cfg, root, candidate, request, allowed, source=None, files=None, stop=lambda: False,
                      purpose="corroboration", expected_config=None):
    """Execute the exact reviewed diagnostic sequence through the normal runner."""
    p = policy(cfg)
    check, actions = diagnostic_plan(p, request, allowed)
    identity = c.digest(["diagnostic", test_identity(p, check), actions])
    row = run_review(cfg, root, candidate, stop=stop, final=True, only=check["id"],
                     source=source, files=files, purpose=purpose, diagnostic=(identity, actions),
                     expected_config=expected_config, check_override=check)[0]
    if not row.get("evidence"):
        raise RuntimeError(row.get("error") or row["status"])
    evidence = row["evidence"]
    config = manager(root, p, readonly=True).evidence_config(evidence)
    return evidence, dict(project=p["project"], platform=check["platform"], candidate=candidate,
                          config=config, test_id=identity, actions=actions)


def diagnostic_findings(cfg, root, candidate, diagnostics, proposals, definitions, path, a, source, files, stop):
    """Corroborate only the requested original sequence, then admit through normal triage."""
    p = policy(cfg)
    records = []
    m = manager(root, p, readonly=True)
    for proposal in proposals:
        name = proposal.get("reproduction", "")
        if not name.startswith("native-diagnostic:") or proposal.get("severity") not in ("critical", "high", "medium"):
            continue
        try:
            index = int(name.split(":", 1)[1])
            if index < 0 or any(record["index"] == index for record in records):
                continue
            row = diagnostics[index]
            request = row["request"]
            check, actions = diagnostic_plan(p, request, definitions)
            rid = request["requirement_id"]
            paths = check["paths"]
            if not paths and request.get("check_id", "").startswith("guest:") and cfg.get("tasks_file"):
                tasks = json.loads(Path(cfg["tasks_file"]).read_text(encoding="utf-8-sig"))
                if isinstance(tasks, dict):
                    tasks = tasks["tasks"]
                paths = [path for task in tasks if rid in task.get("requirement_ids", [])
                         for path in task["scope"]]
            if (row["status"] != "failed" or set(proposal.get("requirement_ids", [])) != {rid}
                    or not proposal.get("files") or any(not any(c.path_matches(f, pattern) for pattern in paths)
                                                      or f not in files for f in proposal["files"])):
                continue
            config = m.evidence_config(row["evidence"])
            binding = dict(project=p["project"], platform=check["platform"], candidate=candidate, config=config,
                           test_id=c.digest(["diagnostic", test_identity(p, check), actions]), actions=actions)
            if not m.matches(row["evidence"], **binding, failed=True):
                continue
            if "corroboration" not in row:
                try:
                    repeat, _ = diagnostic_replay(cfg, root, candidate, request, definitions, source, files, stop,
                                                  expected_config=config)
                    row["corroboration"] = {"evidence": repeat, "status": m.describe(repeat)["status"]}
                except (ValueError, OSError, RuntimeError) as exc:
                    row["corroboration"] = {"status": "unavailable", "error": str(exc)}
            repeat = row["corroboration"].get("evidence")
            if row["corroboration"]["status"] == "passed":
                row["classification"] = "flaky"
            if not m.matches(repeat, **binding, failed=True):
                continue
            first = json.loads((m.root / (row["evidence"] + ".json")).read_text(encoding="utf-8"))
            second = json.loads((m.root / (repeat + ".json")).read_text(encoding="utf-8"))
            if len(first["results"]) != len(second["results"]):
                continue
            records.append({"index": index, "requirements": [rid], "identities": [name],
                            "files": proposal["files"], "native_diagnostic": {
                                "request": request, "identity": binding["test_id"], "evidence": [row["evidence"], repeat]},
                            "candidate": candidate})
        except (IndexError, KeyError, ValueError, OSError, RuntimeError):
            continue
    if records:
        a.write_json(path, {"candidate": candidate, "records": records})
        for record in records:
            record.update(path=str(path), sha256=a.sha_file(path))
    return records


def validate_diagnostic_record(cfg, root, candidate, record, definitions):
    p = policy(cfg)
    request = record["request"]
    check, actions = diagnostic_plan(p, request, definitions)
    config = environment(p, check, candidate, root)
    identity = c.digest(["diagnostic", test_identity(p, check), actions])
    m = manager(root, p, readonly=True)
    evidence = record["evidence"]
    binding = dict(project=p["project"], platform=check["platform"], candidate=candidate, config=config,
                   test_id=identity, actions=actions)
    if (identity != record["identity"] or len(set(evidence)) != 2
            or not all(m.matches(e, **binding, failed=True) for e in evidence)):
        raise ValueError("Native diagnostic reproduction changed")
    return identity


def matches_failure(cfg, root, candidate, check_id, evidence, config=None):
    p = policy(cfg)
    check = next((item for item in p["checks"] if item["id"] == check_id), None)
    if not check or not isinstance(evidence, list) or len(evidence) != 2 or evidence[0] == evidence[1]:
        return False
    try:
        config = config if config is not None else environment(p, check, candidate, root)
        m = manager(root, p, readonly=True)
        valid = all(m.matches(e, project=p["project"], platform=check["platform"], candidate=candidate,
                             config=config, test_id=test_identity(p, check), actions=check_plan(check), failed=True)
                   for e in evidence)
        if not valid:
            return False
        outcomes = [json.loads((m.root / (e + ".json")).read_text(encoding="utf-8"))["results"] for e in evidence]
        return len(outcomes[0]) == len(outcomes[1])
    except (OSError, ValueError, KeyError, __import__("sqlite3").Error):
        return False


def run_review(cfg, root, candidate, changed=None, stop=lambda: False, final=False, only=None,
               impact=None, source=None, files=None, definitions=None, purpose="verification",
               expected_config=None, diagnostic=None, check_override=None, prepared_lease=None,
               preserve_leases=(), retain_on_miss=False, guest_rows=()):
    p = policy(cfg)
    if not p:
        return []
    ordinary = purpose == "verification"
    m = manager(root, p)
    shared = {}
    if guest_rows and ordinary and definitions is not None and verify_guest_acceptance(
            cfg, root, candidate, guest_rows, definitions):
        for guest in guest_rows:
            rid = guest["request"]["requirement_id"]
            for check in applicable_checks(p, definitions):
                if (check["requirements"] == [rid] and check.get("guest_job") == guest["request"].get("job")
                        and check["platform"] == p["guest_acceptance"][rid]
                        and guest["test"] == test_identity(p, check)):
                    shared[check["id"]] = guest
    m.recover(preserve=preserve_leases)
    results = []
    bindings = {}
    lease = None
    lease_key = None
    started = __import__("time").monotonic()
    try:
        for check in ([check_override] if check_override else applicable_checks(p, definitions)):
            if only is not None and check["id"] != only:
                continue
            from verification import native_selection
            selection, reason = native_selection(check, impact,
                (cfg.get("protected_suite") or {}).get("checks", []), final, only)
            row = {"id": check["id"], "platform": check["platform"], "status": "unavailable",
                   "selection": reason}
            results.append(row)
            attempt = None
            evidence = None
            try:
                identity, actions = diagnostic or (test_identity(p, check), check_plan(check))
                # An already attempted check needs attention even if normally deferred.
                if ordinary and selection == "defer":
                    prior = m.has_candidate_test(p["project"], check["platform"], candidate, identity, actions)
                    if "recovery" in check:
                        from . import recovery_bridge
                        prior = prior or m.has_candidate_test(p["project"], check["platform"], candidate,
                                                               recovery_bridge.preflight_identity(identity), actions)
                    if not prior:
                        row.update(status="deferred", purpose="acceptance", reused=False)
                        continue
                if "recovery" in check and purpose == "verification" and not diagnostic:
                    from . import recovery_bridge
                    attempt = m.begin_attempt(p["project"], check["platform"], candidate,
                        recovery_bridge.preflight_identity(identity), actions, purpose=purpose)
                    if stop():
                        row["status"] = "cancelled"
                        m.attempt_error(attempt, "Native recovery cancelled")
                        continue
                    config = environment(p, check, candidate, root, source, files, stop)
                    if expected_config is not None and config != expected_config:
                        raise ValueError("Native runtime differs from the original observation")
                    cached = (recovery_bridge.reusable(cfg, p, root, candidate, check, config,
                              identity, actions, attempt[0]) if only is None else None)
                    if cached:
                        m.reuse_attempt(attempt)
                        attempt = None
                        row.update(cached, status="passed", reused=True)
                        continue
                    row.update(recovery_bridge.run(cfg, p, root, candidate, check, config,
                                                   source, files, stop, identity, actions))
                    m.reuse_attempt(attempt)
                    attempt = None
                    row.update(status="passed", reused=False)
                    continue
                attempt = m.begin_attempt(p["project"], check["platform"], candidate, identity,
                                          actions, config=expected_config, purpose=purpose)
                if stop():
                    row["status"] = "cancelled"
                    m.attempt_error(attempt, "Native review cancelled")
                    continue
                phase = time.monotonic()
                config = environment(p, check, candidate, root, source, files, stop)
                if expected_config is not None and config != expected_config:
                    raise ValueError("Native runtime differs from the original observation")
                row["build_resolution_seconds"] = round(time.monotonic() - phase, 3)
                m.bind_attempt(attempt, config)
                fixture = fixture_contract(check)
                binding = dict(project=p["project"], platform=check["platform"], candidate=candidate,
                               config=config, test_id=identity, actions=actions)
                bindings[check["id"]] = binding
                if check["id"] in shared and m.matches(shared[check["id"]]["evidence"], **binding, failed=False):
                    m.reuse_attempt(attempt)
                    attempt = None
                    evidence = shared[check["id"]]["evidence"]
                    row.update(status="passed", evidence=evidence, reused=True, observation=m.describe(evidence),
                               shared_obligation="guest:" + check["requirements"][0])
                    continue
                evidence = m.find_verified(exclude=attempt[0], **binding) if ordinary and not final and only is None else None
                if evidence:
                    m.reuse_attempt(attempt)
                    attempt = None
                    row.update(status="passed", evidence=evidence, reused=True, observation=m.describe(evidence))
                    continue
                key = (check["platform"], c.digest(config), check.get("memory_mb", 2048), check.get("ttl", 600))
                reusable = (diagnostic is None and
                            (check["platform"] == "web" and (fixture is None or fixture["reset"] != "fresh")
                             or bool(fixture and fixture["reset"] == "app_data")))
                using_prepared = bool(prepared_lease)
                if prepared_lease:
                    prepared = m.lease(prepared_lease)
                    if (prepared["state"] != "ready" or prepared["platform"] != check["platform"]
                            or json.loads(prepared["candidate"]) != candidate
                            or json.loads(prepared["config"]) != config):
                        raise ValueError("Prepared guest lease differs from selected candidate or environment")
                    if lease and lease != prepared_lease:
                        m.close(lease)
                    lease = prepared_lease
                    lease_key = key
                    reusable = False
                    prepared_lease = None
                elif lease and (key != lease_key or not reusable):
                    m.close(lease)
                    lease = None
                if lease and not using_prepared:
                    m.reset(lease)
                elif not lease:
                    phase = time.monotonic()
                    lease = m.acquire(p["project"], check["platform"], candidate, config, key[2], key[3])
                    row["acquisition_seconds"] = round(time.monotonic() - phase, 3)
                    lease_key = key
                keep = reusable or (retain_on_miss and using_prepared)
                evidence = m.execute(lease, identity, actions, keep=keep, stop=stop,
                                     attempt=attempt, fixture=fixture, source=source, files=files,
                                     **({"prepared_visual": True} if using_prepared and isinstance(actions, dict)
                                        and actions.get("visual_actions") else {}))
                m.finish_attempt(attempt, evidence)
                attempt = None
                if keep and not reusable:
                    detail = json.loads(Path(m.describe(evidence)["artifact"]).read_text(encoding="utf-8"))
                    receipt = detail["results"][0].get("receipt", {}) if detail["results"] else {}
                    if "RECOVERABLE_MISS" in receipt.get("stdout", ""):
                        row["retained_lease"] = lease
                    else:
                        m.close(lease)
                    keep = False
                if not keep:
                    lease = None
                row["evidence"] = evidence
                observation = m.describe(evidence)
                row["status"] = observation["status"]
                row["observation"] = observation
            except Exception as exc:
                row["error"] = str(exc)[:1000]
                row["classification"] = "infrastructure"
                row["status"] = "cancelled" if stop() else "unavailable"
                if attempt is not None:
                    m.attempt_error(attempt, exc)
                if lease:
                    try:
                        if m.lease(lease)["state"] == "ready":
                            m.close(lease)
                        else:
                            m.unlock(lease)
                            m.recover()
                    except Exception as cleanup_error:
                        row["cleanup_error"] = str(cleanup_error)[:1000]
                        m.unlock(lease)
                    lease = None
            finally:
                if attempt is not None:
                    m.finish_attempt(attempt, evidence)
    finally:
        if lease:
            try:
                m.close(lease)
            except Exception as exc:
                for row in results:
                    if (row.get("observation") or {}).get("lease") == lease:
                        row.update(status="inconclusive", cleanup_error=str(exc)[:1000])
    elapsed = round(__import__("time").monotonic() - started, 3)
    for row in results:
        if row.get("evidence") and not row.get("retained_lease") and not row.get("recovery"):
            try:
                row["observation"] = m.describe(row["evidence"])
                if row["status"] == "passed" and purpose in ("verification", "repair") and not m.verify(
                        row["evidence"], **bindings[row["id"]]):
                    row["status"] = "inconclusive"
                if row["status"] == "failed" and not m.matches(row["evidence"], **bindings[row["id"]], failed=True):
                    row["status"] = "inconclusive"
            except (OSError, ValueError, KeyError) as exc:
                row.update(status="inconclusive", error=str(exc)[:1000])
        if row["status"] not in ("deferred", "unavailable"):
            row["classification"] = ("behavioral" if row["status"] == "failed" else
                                     "verified" if row["status"] == "passed" else "operational")
        row["review_seconds"] = elapsed
        row["selected_count"] = sum(r["status"] != "deferred" and not r.get("reused") for r in results)
        row["available_count"] = len(p["checks"])
        row["applicable_count"] = len(applicable_checks(p, definitions))
        row["reused_count"] = sum(bool(r.get("reused")) for r in results)
        row["executed_count"] = sum(bool(r.get("evidence")) and not r.get("reused") for r in results)
    return results


def corroborate(cfg, root, candidate, rows, proposals, source, files, stop):
    """Replay only approved failed checks explicitly identified by independent QA."""
    p = policy(cfg)
    approved = [{"reproduction": "native:" + check["id"], "severity": check["finding"]["severity"],
                 "requirement_ids": check["requirements"], "files": check["finding"]["files"]}
                for check in p["checks"] if check.get("finding")]
    for proposal in list(proposals) + approved:
        if proposal.get("severity") not in ("critical", "high", "medium"):
            continue
        reproduction = proposal.get("reproduction", "")
        if not reproduction.startswith("native:"):
            continue
        check = next((x for x in p["checks"] if x["id"] == reproduction[7:]), None)
        row = next((x for x in rows if check and x["id"] == check["id"]), None)
        if (not check or not row or row.get("status") != "failed" or not row.get("evidence")
                or set(proposal.get("requirement_ids", [])) != set(check["requirements"])
                or not proposal.get("files") or any(not any(c.path_matches(f, pattern)
                    for pattern in check["paths"]) or (files is not None and f not in files)
                    for f in proposal["files"])):
            continue
        if "corroboration" in row:
            continue
        m = manager(root, p)
        pconfig = m.evidence_config(row["evidence"])
        if pconfig is None or not m.matches(row["evidence"], project=p["project"], platform=check["platform"],
                candidate=candidate, config=pconfig, test_id=test_identity(p, check),
                actions=check_plan(check), failed=True):
            continue
        repeat = run_review(cfg, root, candidate, stop=stop, final=True, only=check["id"],
                            source=source, files=files, purpose="corroboration", expected_config=pconfig)
        prior = repeat[0]
        row["corroboration"] = {"evidence": prior.get("evidence"), "status": prior["status"]}
        if prior.get("error"):
            row["corroboration"]["error"] = prior["error"]
        if prior["status"] == "passed":
            row["classification"] = "flaky"
        repeat_id = prior.get("evidence")
        if repeat_id and matches_failure(cfg, root, candidate, check["id"], [row["evidence"], repeat_id], config=pconfig):
            row["reproduction"] = [row["evidence"], repeat_id]


def findings(cfg, root, candidate, rows, files, definitions, path, a, proposed=()):
    """Only operator-scoped, twice-observed assertion failures may enter triage."""
    p = policy(cfg)
    proposals, records = [], []
    for row in rows:
        check = next((x for x in p["checks"] if x["id"] == row["id"]), None)
        raw = next((f for f in proposed if check and f.get("reproduction") == "native:" + row["id"]
                    and f.get("severity") in ("critical", "high", "medium")
                    and set(f.get("requirement_ids", [])) == set(check["requirements"])
                    and f.get("files") and all(name in files and any(c.path_matches(name, pattern)
                        for pattern in check["paths"]) for name in f["files"])), None)
        if not check or not (check.get("finding") or raw) or not matches_failure(
                cfg, root, candidate, check["id"], row.get("reproduction")):
            continue
        f = raw or check["finding"]
        if raw:
            if (set(raw.get("requirement_ids", [])) != set(check["requirements"])
                    or any(not any(c.path_matches(name, pattern) for pattern in check["paths"])
                           for name in raw.get("files", []))):
                continue
        if (f.get("severity") not in ("critical", "high", "medium") or not f.get("files")
                or any(name not in files for name in f["files"])
                or any(r not in definitions for r in check["requirements"])):
            continue
        reproduction = "native:" + check["id"]
        if not raw:
            proposals.append({"severity": f["severity"], "files": f["files"],
            "requirement_ids": check["requirements"], "summary": f["summary"],
            "evidence": "Repeated native assertion failure: " + check["id"],
            "reproduction": reproduction, "remediation": f["remediation"], "acceptance": f["acceptance"]})
        records.append({"index": check["id"], "requirements": check["requirements"],
                        "identities": [reproduction], "native": row["reproduction"],
                        "files": f["files"]})
    if records:
        a.write_json(path, {"candidate": candidate, "records": records})
        for record in records:
            record.update(path=str(path), sha256=a.sha_file(path))
    return proposals, records


def release_ready(cfg, root, candidate, rows, definitions=None):
    p = policy(cfg)
    if not p:
        return True
    try:
        m = manager(root, p, readonly=True)
        by_id = {r["id"]: r for r in rows}
        if len(by_id) != len(rows):
            return False
        eligible = applicable_checks(p, definitions)
        for rid, platforms in p.get("required_platforms", {}).items():
            if definitions is not None and rid not in definitions:
                continue
            if any(p.get("guest_acceptance", {}).get(rid) != platform and
                   not any(rid in check["requirements"] and check["platform"] == platform
                           for check in eligible) for platform in platforms):
                return False
        for check in eligible:
            row = by_id.get(check["id"], {})
            config = environment(p, check, candidate, root)
            if "recovery" in check:
                from . import recovery_bridge
                if (row.get("status") != "passed" or row.get("platform") != check["platform"]
                        or not recovery_bridge.verify(cfg, p, root, candidate, check, config, row,
                                                      test_identity(p, check), check_plan(check))):
                    return False
                continue
            if (row.get("status") != "passed" or row.get("platform") != check["platform"]
                    or not m.verify(row.get("evidence"), project=p["project"], platform=check["platform"],
                                    candidate=candidate, config=config, test_id=test_identity(p, check), actions=check_plan(check))):
                return False
        return True
    except (OSError, ValueError, KeyError, TypeError, __import__("sqlite3").Error):
        return False

