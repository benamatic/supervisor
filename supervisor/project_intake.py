"""Hash-bound conversational intake, review and explicit project approval."""
from __future__ import annotations

import hashlib
import html
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import uuid
from urllib.parse import urlsplit
from urllib.request import urlopen

from supervisor import governance, intake_assurance, project_contract as cc, sprint_loop

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "tools"), str(ROOT / "supervisor")]
import adoption
import adapter
import onboarding_plan
import product_discovery
from native_qa.locking import try_lock

MAX_ATTACHMENT = 64 * 1024 * 1024


def sha(value):
    return hashlib.sha256(value).hexdigest()


def atomic_bytes(path, raw):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + "." + uuid.uuid4().hex)
    try:
        with tmp.open("xb") as stream:
            stream.write(raw)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)


def immutable(path, raw):
    if path.exists():
        if path.read_bytes() != raw:
            raise ValueError("Immutable intake record differs")
    else:
        atomic_bytes(path, raw)


def intake_dir(root, intake_id=None):
    root = Path(root)
    if not intake_id:
        pointer = root / "agency/current-intake.json"
        if not pointer.is_file():
            raise ValueError("No current intake")
        intake_id = cc.read_json(pointer)["intake_id"]
    if not re.fullmatch(r"[a-f0-9]{32}", intake_id):
        raise ValueError("Invalid intake ID")
    directory = root / "agency/intakes" / intake_id
    if not directory.is_dir():
        raise ValueError("Unknown intake")
    return directory


def status(root):
    try:
        directory = intake_dir(root)
    except ValueError:
        return None
    state = cc.read_json(directory / "intake.json")
    return {key: state.get(key) for key in ("intake_id", "phase", "objective",
            "current_review_sha256", "review_path", "question", "error", "source_root", "approval_path")}


def _locked(root):
    root = Path(root)
    root.mkdir(parents=True, exist_ok=True)
    lock = try_lock(root / "intake.lock")
    if lock is None:
        raise ValueError("Another intake operation is active")
    return lock


def github_url(location):
    url = urlsplit(location)
    if (url.scheme != "https" or url.netloc != "github.com" or url.query or url.fragment
            or not re.fullmatch(r"/[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+/?", url.path)):
        raise ValueError("Provide a canonical HTTPS GitHub repository URL")
    return "https://github.com/" + url.path.strip("/").removesuffix(".git")


def _git(root, *args):
    env = dict(os.environ, GIT_TERMINAL_PROMPT="0")
    result = subprocess.run(["git", "-c", "core.hooksPath=" + os.devnull, *args],
                            cwd=root, env=env, capture_output=True, text=True, timeout=120)
    if result.returncode:
        raise ValueError("Authorized Git source access failed: " + args[0])
    return result.stdout.strip()


def resolve_source(root, directory, data):
    location = data.get("location") or data.get("source")
    if location and "://" in location:
        url = github_url(location)
            # Repository storage must remain separate from intake/control.
        target = Path(os.environ.get("LOCALAPPDATA", Path.home() / ".local/share")) / "Supervisor/workspaces" / directory.name
        target.parent.mkdir(parents=True, exist_ok=True)
        if target.exists():
            raise ValueError("Reserved repository workspace already exists")
        _git(target.parent, "clone", "--no-checkout", "--", url, str(target))
        requested = data.get("repository_ref") or "HEAD"
        if requested.startswith("-"):
            raise ValueError("Invalid Git reference")
        commit = _git(target, "rev-parse", "--verify", requested + "^{commit}")
        _git(target, "checkout", "--detach", commit)
        return target, "existing", {"url": url, "ref": requested, "commit": commit}
    if location:
        target = Path(location).absolute()
        if target.exists():
            target = adoption.plain_root(target)
            if not target.is_dir():
                raise ValueError("Project location must be a directory")
            mode = "existing" if any(target.iterdir()) else "new"
        else:
            target = target.resolve()
            mode = "new"
        return target, mode, None
    target = Path(os.environ.get("LOCALAPPDATA", Path.home() / ".local/share")) / "Supervisor/workspaces" / directory.name
    return target.resolve(), "new", None


def store_attachment(root, name, raw):
    if Path(name).name != name or adoption.sensitive(name) or not name or len(raw) > MAX_ATTACHMENT:
        raise ValueError("Invalid nonsecret attachment")
    key = uuid.uuid4().hex
    folder = Path(root) / "agency/uploads" / key
    immutable(folder / name, raw)
    governance.atomic(folder / "attachment.json", {"name": name, "sha256": sha(raw)})
    return key


def _pin(directory, value, kind, service_root):
    provenance = str(value)
    if isinstance(value, dict):
        key = value.get("attachment_id", "")
        if not re.fullmatch(r"[a-f0-9]{32}", key):
            raise ValueError("Invalid attachment ID")
        upload = Path(service_root) / "agency/uploads" / key
        record = cc.read_json(upload / "attachment.json")
        path = upload / record["name"]
        raw = path.read_bytes()
        if sha(raw) != record["sha256"]:
            raise ValueError("Attachment changed")
        name = path.name
        provenance = name
    elif "://" in value:
        url = urlsplit(value)
        if url.scheme != "https" or url.username or url.password or url.query or url.fragment:
            raise ValueError("Reference URL must use HTTPS without credentials")
        with urlopen(value, timeout=20) as response:
            raw = response.read(MAX_ATTACHMENT + 1)
            provenance = response.geturl()
        name = Path(url.path).name or "reference.txt"
    else:
        entry = adoption.input_record(value, limit=MAX_ATTACHMENT)
        path = Path(entry["path"])
        name, raw = path.name, path.read_bytes()
        if sha(raw) != entry["sha256"]:
            raise ValueError("Reference changed while reading")
    if adoption.sensitive(name) or len(raw) > MAX_ATTACHMENT:
        raise ValueError("Invalid nonsecret intake reference")
    try:
        decoded = raw.decode("utf-8-sig")
        if adoption.evidence_text(raw) != decoded:
            raise ValueError("Reference contains sensitive lines; provide a sanitized copy")
    except UnicodeDecodeError:
        pass
    dest = directory / "context" / sha(raw) / name
    immutable(dest, raw)
    return {"path": str(dest), "sha256": sha(raw), "kind": kind, "purpose": name}, provenance


def _verify_context(context):
    for row in context:
        path = Path(row["path"])
        if not path.is_file() or sha(path.read_bytes()) != row["sha256"]:
            raise ValueError("Pinned context changed: " + row["purpose"])


def _source_evidence(state, *, excerpts=True):
    if state["mode"] == "new":
        path = Path(state["source_root"])
        if path.exists() and (not path.is_dir() or any(path.iterdir())):
            raise ValueError("Proposed new workspace is no longer empty")
        return {"source_id": None, "files": [], "excerpts": {}}
    source = Path(state["source_root"])
    evidence = adoption.inventory(source, state["exclusions"], state["opaque_tracked_secrets"],
                                  include_excerpts=excerpts)
    measured = adapter.snapshot({"mode": "project", "source_root": str(source),
                                 "source_excludes": state["exclusions"]})
    evidence["source_id"] = measured["source_id"]
    return evidence


def investigate(root, directory, state, evidence):
    """Read-only investigation; reuse only a matching source and request identity."""
    hashes = evidence["file_hashes"]
    source_id = evidence["source_id"]
    focus = "structure, documented behavior, and actual development/delivery workflows"
    cache_key = sha(governance.canonical([source_id, [r["sha256"] for r in state["context"]
                                                       if r["kind"] != "discovery"], focus]))
    cache = directory / "investigations" / (cache_key + ".json")
    if cache.is_file():
        return cc.read_json(cache)
    metadata = product_discovery.discover(evidence)
    prompt = ("Investigate the provided source inventory and file excerpts read-only. Return JSON only: "
              "{schema_version:1,source_id,focus,findings:[{statement,refs:[{path,sha256}],status:observed|documented|inferred}],"
              "commands:[{purpose,argv,cwd,status,refs}],unknowns:[{description}],prerequisites:[{reason}]}. "
              "Echo exact source_id and focus. Every finding and command must cite actual relative source paths from file_hashes; "
              "the host resolves SHA-256 from that inventory. Commands can only be documented/inferred, never claim to have executed them. "
              "Do not alter source or install anything; note unavailable evidence.")
    payload = {"evidence": evidence, "focus": focus, "source_id": source_id, "metadata": metadata,
               "objective": state["objective"]}
    value = adoption.codex_request(prompt, payload, settings_root=Path(root) / "agency",
                                   pinned_context=state["context"], source_root=state["source_root"])
    try:
        cc.validate_message("intake_investigation", value)
    except ValueError as error:
        value = adoption.codex_request(prompt + "\nCorrect validation error " + str(error),
                                       {**payload, "invalid_investigation": value}, settings_root=Path(root) / "agency",
                                       pinned_context=state["context"], source_root=state["source_root"])
        cc.validate_message("intake_investigation", value)
    if value["source_id"] != source_id or value["focus"] != focus:
        raise ValueError("Investigation binding mismatch")
    for row in value["findings"] + value["commands"]:
        if row.get("status") not in ("observed", "documented", "inferred") or not row.get("refs"):
            raise ValueError("Investigation requires source-backed facts")
        for ref in row["refs"]:
            path = ref["path"]
            if path not in hashes:
                raise ValueError("Investigation citation is not in the measured source: " + str(path))
            # The host, rather than the model, binds the actual inventory digest.
            ref["sha256"] = hashes[path]
    for command in value["commands"]:
        cwd = Path(command["cwd"])
        if (cwd.is_absolute() or ".." in cwd.parts or command["status"] == "observed" or
                not isinstance(command["argv"], list) or not all(isinstance(v, str) for v in command["argv"])):
            raise ValueError("Unsafe or unsupported investigation command")
    record = {"source_id": source_id, "discovery": metadata, "investigation": value,
              "source_hashes": hashes, "cache_key": cache_key}
    immutable(cache, governance.canonical(record))
    return record


def _propose(root, directory, state):
    context = state["context"]
    _verify_context(context)
    evidence = _source_evidence(state)
    if state["mode"] == "existing":
        # Trusted manifest/workflow discovery retains source hashes rather than running product commands.
        raw = governance.canonical(investigate(root, directory, state, evidence))
        dest = directory / "context" / sha(raw) / "discovery.json"
        immutable(dest, raw)
        context = [row for row in context if row["kind"] != "discovery"]
        context.append({"path": str(dest), "sha256": sha(raw), "kind": "discovery",
                        "purpose": "Source inventory and workflow investigation"})
        state["context"] = context
    fixed = []
    platforms = {}
    for row in context:
        try:
            text = Path(row["path"]).read_text(encoding="utf-8-sig")
        except UnicodeError:
            continue
        evidence["excerpts"][row["path"]] = text
        if row.get("purpose") == state.get("matrix_name"):
            matrix = json.loads(text)
            rows = matrix.get("cases", matrix.get("requirements")) if isinstance(matrix, dict) else matrix
            matrix_evidence = {"required_ids": [r["id"] for r in rows],
                               "excerpts": {"client-acceptance-matrix": text}}
            fixed = onboarding_plan.matrix_requirements(matrix_evidence)
            platforms = onboarding_plan.matrix_platforms(matrix_evidence)
    schema = cc.read_json(ROOT / "supervisor/schemas/project_contract.json")
    prompt = ("Produce the canonical Supervisor project contract v1. Use the conversation, source evidence and fixed "
              "requirement IDs and exact text. Preserve the original IDs across corrections. Select the simplest ordered "
              "sprints and real independently observable acceptance. Include only authorized external or destructive effects "
              "(default none); ordinary local execution is allowed. If consequential intent remains unknown, record it in unknowns. "
              "Mark an unknown consequential only when an unresolved user decision or authority prevents "
              "a faithful contract. Verifying a supplied runtime, executing the CLI, and checking product "
              "behavior are runtime prerequisites or acceptance work. Record these as such, without "
              "asking the owner to verify them. Use supplied evidence and reasonable assumptions for "
              "ordinary technical choices. "
              "Use the trusted proposed project root, mode, repository and context; the host binds these fields. "
              "Each original matrix row must use its exact ID as an outcome and exact text as outcome wording; "
              "each requested platform must have its own criterion.")
    prior = state.get("current_review_sha256")
    prior_contract = cc.read_json(_revision(root, prior) / "contract.json") if prior else None
    payload = {"conversation": state["conversation"], "evidence": evidence, "fixed": fixed,
               "required_platforms": platforms, "root": state["source_root"], "mode": state["mode"],
               "prior_contract": prior_contract, "context": context,
               "operator_constraints": {"target_platform": state.get("target_platform"),
                                        "allowed_platforms": state.get("allowed_platforms"),
                                        "editable_paths": state.get("editable_paths")}}
    prompt += (" Avoid duplicate outcomes for repeated clarification of existing scope. Preserve prior requirement IDs for "
               "the same obligations and do not invent synthetic test implementation obligations. "
               "Partition each obligation into one owning sprint. Each original sprint must deliver meaningful "
               "new working functionality, with independent verification of that increment. Do not create "
               "verification-only sprints or assign later functionality to an earlier outcome. Keep cross-sprint "
               "regression checks in acceptance without duplicating implementation obligations. "
               "Use supported capability identifiers for targets. For ordinary local command-line behavior "
               "use 'cli', for local component behavior use 'component', and omit capability when the "
               "platform alone identifies the observation. Do not use descriptive sentences as capability IDs. "
               "If an operator explicitly grants a named external or destructive effect, preserve precisely that grant for review. "
               "Use checkpoint 'sprint' for ordinary acceptance including persistence and usability within the sprint; "
               "use 'final' only for a real later obligation and give a concrete nonempty defer_reason. "
               "The host will validate every ID, target and conditional field. Return null for absent optional values.")
    def normalize(value):
        # Assurance references are generated by the host and independent QA.
        value["project"].pop("assurance", None)
        value["project"]["root"] = state["source_root"]
        value["project"]["mode"] = state["mode"]
        if state.get("repository"):
            value["project"]["repository"] = state["repository"]
        else:
            value["project"].pop("repository", None)
        value["context"] = context
        if state.get("editable_paths"):
            value["authority"]["editable_paths"] = state["editable_paths"]
        value["authority"]["excluded_paths"] = state["exclusions"]
        value["authority"]["opaque_tracked_secrets"] = state["opaque_tracked_secrets"]
        value = cc.validate_contract(_normalize_target_capabilities(value))
        outcomes = {o["id"]: o for s in value["roadmap"] for o in s["outcomes"]}
        for row in fixed:
            if row["id"] not in outcomes:
                raise ValueError("Contract omitted authoritative matrix ID: " + row["id"])
            # The reviewed matrix row is the authoritative exact wording; the model
            # assigns its sprint and acceptance, while the host preserves the bytes.
            outcomes[row["id"]]["outcome"] = row["text"]
            required = set(platforms.get(row["id"], []))
            actual = {c["target"]["platform"] for c in outcomes[row["id"]]["acceptance"]}
            if not required <= actual:
                raise ValueError("Contract omitted a required target: " + row["id"])
        return value
    read_scope = {"pinned_context": context,
                  "source_root": state["source_root"] if state["mode"] == "existing" else None}
    value = cc.model_value(adoption.codex_request(prompt, payload, cc.model_schema(schema),
                                                 settings_root=Path(root) / "agency", **read_scope), schema)
    try:
        value = normalize(value)
    except ValueError as error:
        corrected = cc.model_value(adoption.codex_request(prompt + "\nCorrect the specific validation error: " + str(error),
                           {**payload, "invalid_contract": value}, cc.model_schema(schema), settings_root=Path(root) / "agency", **read_scope), schema)
        value = normalize(corrected)
    findings = None
    for attempt in range(3):
        try:
            value = intake_assurance.prepare(directory, value, state, fixed, Path(root) / "agency", findings=findings)
            break
        except ValueError as error:
            findings = str(error)
            immutable(directory / "assurance-drafts" / cc.contract_sha256(value) / "contract.json",
                      governance.canonical(value))
            governance.atomic(directory / f"assurance-rejection-{attempt + 1}.json",
                              {"contract_sha256": cc.contract_sha256(value), "reason": str(error)})
            if attempt == 2:
                raise
            corrected = cc.model_value(adoption.codex_request(
                prompt + "\nRevise the draft to address consequential independent intake findings. "
                "Resolve routine design choices with explicit assumptions and observable acceptance. "
                "Preserve the user's scope and authority. Findings: " + str(error),
                {**payload, "reviewed_contract": value}, cc.model_schema(schema),
                settings_root=Path(root) / "agency", **read_scope), schema)
            value = normalize(corrected)
    state["source_id"] = evidence["source_id"]
    return value


def _normalize_target_capabilities(value):
    """Canonicalize unambiguous draft labels used for local observation."""
    aliases = {
        "local python command-line execution": "cli",
        "local command-line execution": "cli",
        "local cli": "cli",
        "web browser": "browser",
        "browser interaction": "browser",
        "http api": "api",
    }
    for sprint in value["roadmap"]:
        for outcome in sprint["outcomes"]:
            for criterion in outcome["acceptance"]:
                target = criterion["target"]
                capability = target.get("capability")
                if isinstance(capability, str):
                    label = capability.strip().lower()
                    if label in aliases:
                        target["capability"] = aliases[label]
    return value


def _revision(root, digest):
    if not isinstance(digest, str) or not re.fullmatch(r"[a-f0-9]{64}", digest):
        raise ValueError("Invalid contract hash")
    return Path(root) / "agency/contracts" / digest


def render(raw):
    contract = cc.validate_contract(json.loads(raw))
    if cc.canonical_bytes(contract) != raw:
        raise ValueError("Review must render exact canonical contract")
    def esc(value):
        return html.escape(str(value), quote=True)
    body = ["<!doctype html><html lang='en'><head><meta charset='utf-8'><title>Project review</title></head><body>",
            "<h1>" + esc(contract["project"]["name"]) + "</h1>",
            "<p>Contract SHA-256: " + sha(raw) + "</p>",
            "<h2>Objective</h2><p>" + esc(contract["objective"]) + "</p>"]
    for key in ("project", "roadmap", "authority", "constraints", "assumptions", "unknowns", "prerequisites", "context"):
        body.extend(["<h2>" + esc(key.capitalize()) + "</h2><pre>",
                     esc(json.dumps(contract[key], indent=2, ensure_ascii=False)), "</pre>"])
    return ("".join(body) + "</body></html>").encode("utf-8")


def review(root, intake_id, contract_sha256):
    directory = intake_dir(root, intake_id)
    state = cc.read_json(directory / "intake.json")
    if contract_sha256 != state.get("current_review_sha256"):
        raise ValueError("Stale review")
    revision = _revision(root, contract_sha256)
    raw = (revision / "contract.json").read_bytes()
    report = (revision / "review.html").read_bytes()
    if sha(raw) != contract_sha256 or report != render(raw):
        raise ValueError("Review integrity mismatch")
    return report


def _save_review(root, directory, state):
    state["phase"] = "investigating"
    governance.atomic(directory / "intake.json", state)
    try:
        value = _propose(root, directory, state)
        raw = cc.canonical_bytes(value)
        digest = sha(raw)
        rev = _revision(root, digest)
        report = render(raw)
        immutable(rev / "contract.json", raw)
        immutable(rev / "review.html", report)
        immutable(rev / "context-manifest.json", governance.canonical(value["context"]))
        state.update(current_review_sha256=digest, review_path=str(rev / "review.html"),
                     phase="review", question=None, error=None)
        consequential = [u["description"] for u in value["unknowns"] if u["consequential"]]
        if consequential:
            state.update(phase="clarification", question="\n".join(consequential))
    except Exception as exc:
        state.update(phase="error", error=str(exc))
        governance.atomic(directory / "intake.json", state)
        raise
    governance.atomic(directory / "intake.json", state)
    return status(root)


def submit(root, data):
    from supervisor.local_service import require_current_profile
    require_current_profile(root)
    lock = _locked(root)
    try:
        root = Path(root)
        intake_id = data.get("intake_id") or uuid.uuid4().hex
        if not re.fullmatch(r"[a-f0-9]{32}", intake_id):
            raise ValueError("Invalid intake ID")
        directory = root / "agency/intakes" / intake_id
        directory.mkdir(parents=True, exist_ok=False)
        source, mode, repository = resolve_source(root, directory, data)
        if mode == "existing":
            from supervisor.local_service import control, project_profile
            if project_profile(control(source)).exists():
                raise ValueError("Existing project already has a profile; use its compatible release or explicit migration")
        if source == root or source.is_relative_to(root) or root.is_relative_to(source):
            raise ValueError("Source and control locations overlap")
        rows = []
        entries = [(item, "attachment") for item in data.get("attachments", [])]
        entries += [(item, "reference") for item in data.get("references", [])]
        entries += [(data[key], kind) for key, kind in (("spec", "reference"),
                    ("acceptance_matrix", "reference"), ("handoff", "handoff"), ("session_handoff", "handoff")) if data.get(key)]
        manifest = []
        for item, kind in entries:
            row, provenance = _pin(directory, item, kind, root)
            rows.append(row)
            manifest.append({**row, "provenance": provenance})
        objective = data["objective"].strip()
        raw = objective.encode("utf-8")
        if adoption.evidence_text(raw) != objective:
            raise ValueError("Provide a nonsecret project request")
        request_path = directory / "context" / sha(raw) / "request.txt"
        immutable(request_path, raw)
        rows.append({"path": str(request_path), "sha256": sha(raw), "kind": "request", "purpose": "Original request"})
        manifest.append({**rows[-1], "provenance": "operator prompt"})
        governance.atomic(directory / "context-manifest.json", manifest)
        state = {"intake_id": intake_id, "project_id": uuid.uuid4().hex, "objective": objective,
                 "conversation": [{"role": "user", "text": objective}], "source_root": str(source),
                 "mode": mode, "repository": repository, "context": rows,
                 "matrix_name": Path(data["acceptance_matrix"]).name if data.get("acceptance_matrix") else None,
                 "exclusions": adapter.checkout_excludes(source, ROOT) if mode == "existing" else [],
                 "opaque_tracked_secrets": bool(data.get("opaque_tracked_secrets")),
                 "editable_paths": data.get("editable_paths"), "target_platform": data.get("target_platform"),
                 "allowed_platforms": data.get("allowed_platforms"),
                 "runtime_profile": data.get("runtime_profile")}
        governance.atomic(root / "agency/current-intake.json", {"intake_id": intake_id})
        return _save_review(root, directory, state)
    finally:
        lock.close()


def clarify(root, intake_id, answer, reviewed_sha256=None):
    from supervisor.local_service import require_current_profile
    require_current_profile(root)
    lock = _locked(root)
    try:
        directory = intake_dir(root, intake_id)
        state = cc.read_json(directory / "intake.json")
        if state.get("approval_path"):
            raise ValueError("Approved project requires a separately reviewed revision")
        if state["phase"] == "review" and reviewed_sha256 != state["current_review_sha256"]:
            raise ValueError("Stale review correction; use the current contract hash")
        if reviewed_sha256 and reviewed_sha256 != state.get("current_review_sha256"):
            raise ValueError("Stale review correction")
        if adoption.evidence_text(answer.encode("utf-8")) != answer:
            raise ValueError("Provide a nonsecret clarification")
        state["conversation"].append({"role": "user", "text": answer})
        raw = answer.encode("utf-8")
        correction = directory / "context" / sha(raw) / "correction.txt"
        immutable(correction, raw)
        row = {"path": str(correction), "sha256": sha(raw), "kind": "request", "purpose": "Operator correction"}
        if row not in state["context"]:
            state["context"].append(row)
        return _save_review(root, directory, state)
    finally:
        lock.close()


revise = clarify


def runtime_pin(selected, contract, project_id, control_root=None):
    """Bind only explicitly selected, compatible operator-owned runtime resources."""
    pinned = cc.read_json(Path(selected).resolve(strict=True))
    pin = {}
    worker = pinned.get("execution_worker")
    if worker:
        manifest = Path(worker["manifest"])
        if not manifest.is_absolute() or sha(manifest.read_bytes()) != worker["manifest_sha256"]:
            raise ValueError("Pinned runtime manifest changed")
        pin["execution_worker"] = worker
    if pinned.get("toolchain_root"):
        pin["toolchain_root"] = pinned["toolchain_root"]
    browser_target = any(
        row["target"]["platform"] == "web" or row["target"].get("capability", "").strip().lower()
        in ("browser", "web", "static_web", "web_browser")
        for row in cc.required_criteria(contract)
    )
    selected_native = pinned.get("native_qa") or {}
    selected_web = selected_native.get("builds", {}).get("web")
    if browser_target and selected_web:
        from native_qa import contracts as native_contracts, integration
        deployment = selected_web["deployment"]
        kind = deployment.get("kind")
        if not ((kind == "static_web" and selected_web.get("provider") == "static_web") or
                (kind == "web" and selected_web.get("provider") in (None, "web"))):
            raise ValueError("The reviewed browser runtime must use a registered web provider")
        install_root = Path(selected_native["install_root"]).resolve(strict=True)
        source_root = Path(contract["project"]["root"]).resolve()
        boundaries = [source_root]
        if control_root:
            boundaries.append(Path(control_root).resolve())
        if any(install_root.is_relative_to(root) or root.is_relative_to(install_root) for root in boundaries):
            raise ValueError("Browser installation overlaps the approved product source or project control")
        policy = {"project": native_contracts.identifier("p-" + project_id),
                  "contract_sha256": cc.contract_sha256(contract),
                  "install_root": str(install_root), "max_active": 1, "max_memory_mb": 4096,
                  "builds": {"web": ({"provider": "static_web", "deployment": {
                      "kind": "static_web", "runtime": deployment["runtime"]}} if kind == "static_web" else selected_web)},
                  "checks": [], "guest_acceptance": {}, "required_platforms": {}}
        integration.policy({"native_qa": policy})
        # Checks actual registration and browser/Python executable bytes without
        # provisioning, opening a browser, or acquiring any provider lease.
        integration.check_capability(policy, {"platform": "web"})
        if kind == "web":
            from native_qa.build import check_image
            from native_qa.web import IMAGE
            for image in (selected_web["image"], deployment["runtime_image"]):
                if not isinstance(image, str) or not IMAGE.fullmatch(image):
                    raise ValueError("Dynamic web build and runtime images must be digest pinned")
                check_image(image)
        pin["native_qa"] = policy
    # Explicit Windows/Linux desktop obligations use the already registered VM
    # recipes and typed guest jobs. An OS label by itself remains eligible for
    # ordinary local QA, so bind only criteria that name a desktop capability.
    desktop_capabilities = {"native", "desktop", "desktop_app", "desktop_application", "native_app", "native_gui", "gui"}
    desktop = [row for row in cc.required_criteria(contract)
               if row["target"]["platform"] in ("windows", "linux") and
               row["target"].get("capability", "").strip().lower() in desktop_capabilities]
    if desktop:
        from native_qa import contracts as native_contracts, integration
        builds = selected_native.get("builds", {})
        install_value = selected_native.get("install_root")
        if not install_value:
            raise ValueError("Selected Windows/Linux desktop criteria require a reviewed native QA installation root")
        install_root = Path(install_value).resolve(strict=True)
        source_root = Path(contract["project"]["root"]).resolve()
        boundaries = [source_root]
        if control_root:
            boundaries.append(Path(control_root).resolve())
        if any(install_root.is_relative_to(root) or root.is_relative_to(install_root) for root in boundaries):
            raise ValueError("Native QA installation overlaps the approved product source or project control")
        platforms = sorted({row["target"]["platform"] for row in desktop})
        chosen_builds = dict((pin.get("native_qa") or {}).get("builds", {}))
        checks = []
        guest_acceptance = {}
        required_platforms = {}
        for platform in platforms:
            recipe = builds.get(platform)
            if not isinstance(recipe, dict):
                raise ValueError("Selected runtime profile lacks a reviewed " + platform + " desktop build recipe")
            if recipe.get("deployment", {}).get("kind") != platform:
                raise ValueError("Selected " + platform + " recipe is not a matching desktop deployment")
            chosen_builds[platform] = recipe
            criteria = [row for row in desktop if row["target"]["platform"] == platform]
            aliases = {name for row in criteria for name in (row["id"], row.get("outcome_id")) if name}
            candidates = [check for check in selected_native.get("checks", [])
                          if check.get("platform") == platform and set(check.get("requirements", [])) <= aliases
                          and set(check.get("requirements", []))]
            for row in criteria:
                matches = [check for check in candidates if ({row["id"], row.get("outcome_id")} &
                           set(check.get("requirements", []))) and isinstance(check.get("guest_job"), dict)]
                if len(matches) != 1:
                    raise ValueError("Selected runtime profile needs one exact typed " + platform +
                                     " guest check for criterion " + row["id"])
                check = matches[0]
                bound = {**check, "requirements": [item["id"] for item in criteria
                           if item["id"] in check["requirements"] or item.get("outcome_id") in check["requirements"]]}
                if bound not in checks:
                    checks.append(bound)
                guest_acceptance[row["id"]] = platform
                required_platforms[row["id"]] = [platform]
        policy = {"project": native_contracts.identifier("p-" + project_id),
                  "contract_sha256": cc.contract_sha256(contract), "install_root": str(install_root),
                  "max_active": selected_native.get("max_active", 1),
                  "max_memory_mb": selected_native.get("max_memory_mb", 4096),
                  "builds": chosen_builds, "checks": checks,
                  "guest_acceptance": guest_acceptance, "required_platforms": required_platforms}
        integration.policy({"native_qa": policy})
        for platform in platforms:
            integration.desktop_recipe_ready(policy, platform)
            for check in checks:
                if check["platform"] == platform:
                    integration.check_capability(policy, check)
        pin["native_qa"] = policy
    return pin


def approve(root, intake_id, digest, request_id=None, runtime_profile=None):
    from supervisor.local_service import require_current_profile
    require_current_profile(root)
    lock = _locked(root)
    try:
        root = Path(root)
        directory = intake_dir(root, intake_id)
        state = cc.read_json(directory / "intake.json")
        if digest != state.get("current_review_sha256") or state["phase"] not in ("review", "approved"):
            raise ValueError("Stale approval or review is not ready")
        revision = _revision(root, digest)
        raw = (revision / "contract.json").read_bytes()
        report = review(root, directory.name, digest)
        contract = cc.validate_contract(json.loads(raw))
        if not contract["authority"]["local_execution"] or any(u["consequential"] for u in contract["unknowns"]):
            raise ValueError("Contract is not ready for execution")
        _verify_context(contract["context"])
        intake_assurance.verify(contract)
        manifest = revision / "context-manifest.json"
        canonical_context = governance.canonical(contract["context"])
        if manifest.exists() and manifest.read_bytes() != canonical_context:
            raise ValueError("Context manifest differs from review")
        immutable(manifest, canonical_context)
        approval_path = directory / "approval.json"
        profile_path = directory / "profile/project.json"
        binding = root / "profile-binding.json"
        if binding.is_file() and Path(cc.read_json(binding)["profile"]).resolve() != profile_path.resolve():
            raise ValueError("Service is already bound to a different project; use a separate anchor")
        identity = {"intake_id": directory.name, "project_id": state["project_id"],
                    "contract_sha256": digest, "review_sha256": sha(report),
                    "source_root": state["source_root"], "source_id": state["source_id"],
                    "context_manifest_sha256": sha(manifest.read_bytes())}
        if approval_path.exists():
            approval = cc.validate_message("approval_receipt", cc.read_json(approval_path))
            if any(approval[key] != value for key, value in identity.items()):
                raise ValueError("Existing approval does not match the reviewed project")
        else:
            actual = _source_evidence(state, excerpts=False)["source_id"]
            if actual != identity["source_id"]:
                raise ValueError("Source changed since review; obtain a new review")
            approval = {"schema_version": 1, **identity, "approved_at": governance.utc(),
                        "approved_by": "authenticated local operator", "request_id": request_id or uuid.uuid4().hex}
            cc.validate_message("approval_receipt", approval)
        expected_profile = {"profile_version": 2, "project_id": state["project_id"], "source_root": state["source_root"],
                            "state_dir": str(directory / "profile/state"),
                            "contract": {"path": str(revision / "contract.json"), "sha256": digest},
                            "approval": {"path": str(approval_path), "sha256": sha(governance.canonical(approval))},
                            "protected_codex_permissions": True, "source_exclusions": state["exclusions"]}
        fresh_pin = False
        if profile_path.is_file():
            if not approval_path.is_file():
                raise ValueError("Existing profile lacks its exact approval receipt")
            profile = cc.read_json(profile_path)
            if any(profile.get(key) != value for key, value in expected_profile.items()):
                raise ValueError("Existing profile does not match the reviewed project")
        else:
            profile = {**expected_profile, "enabled": True}
            # Persist a verified initial runtime pin before the receipt is published,
            # so a retry after interruption does not depend on CLI arguments.
            pin = state.get("runtime_pin") if state.get("runtime_pin_contract_sha256") == digest else None
            if pin is None:
                pin = {}
                selected = runtime_profile or state.get("runtime_profile")
                if selected:
                    pin = runtime_pin(selected, contract, state["project_id"], expected_profile["state_dir"])
                    fresh_pin = True
                state["runtime_pin"] = pin
                state["runtime_pin_contract_sha256"] = digest
                governance.atomic(directory / "intake.json", state)
            profile.update(pin)
        cc.validate_message("project_profile.schema", profile)
        state_file = Path(profile["state_dir"]) / "state.json"
        native = profile.get("native_qa", {})
        # An interrupted admission can retain the original pin, but must still
        # verify its live capability before any launch. Approved replay on an
        # already admitted project remains observational.
        if not state_file.is_file() and not fresh_pin and native:
            from native_qa.integration import check_capability, desktop_recipe_ready, policy
            policy({"native_qa": native})
            platforms = set()
            if native.get("builds", {}).get("web"):
                platforms.add("web")
            platforms.update(row.get("platform") for row in native.get("checks", [])
                             if row.get("platform") in ("windows", "linux"))
            for platform in sorted(platforms):
                if platform in ("windows", "linux"):
                    desktop_recipe_ready(native, platform)
                    checks = [row for row in native.get("checks", []) if row.get("platform") == platform]
                    for check in checks:
                        check_capability(native, check)
                else:
                    check_capability(native, {"platform": platform})
        immutable(approval_path, governance.canonical(approval))
        if not profile_path.is_file():
            immutable(profile_path, governance.canonical(profile))
        if state.get("phase") != "approved" or state.get("approval_path") != str(approval_path):
            state.update(phase="approved", approval_path=str(approval_path))
            governance.atomic(directory / "intake.json", state)
        from supervisor.sprint_runtime import profile_inputs
        from supervisor import sprint_state
        checked, receipt = profile_inputs(profile)
        if checked != contract or receipt != approval:
            raise ValueError("Existing profile has different approval inputs")
        if state_file.is_file():
            result = sprint_state.load(state_file)
            if (result["project_id"] != profile["project_id"] or result["contract_sha256"] != digest
                    or result["approval_ref"] != profile["approval"]):
                raise ValueError("Existing state belongs to another approved project")
        else:
            result = sprint_loop.accept_project(contract, approval, profile)
        if not binding.is_file():
            governance.atomic(binding, {"profile": str(profile_path)})
        # An admission interrupted before its first launch may still start;
        # once work or operator control has been recorded, repeat approval is
        # observational and cannot restart or resume it.
        start_required = result["status"] == "idle" and result["generation"] == 0 and not result["active"]
        return {"state": "approved", "intake_id": directory.name, "profile": str(profile_path),
                "admission": result, "start_required": start_required}

    finally:
        lock.close()
