"""Optional policy evolution, isolated from ordinary project execution."""
import json


def policy_role(a, cfg, root, directory, role, packet, should_stop):
    """A fresh read-only CLI in an empty workspace, with a separate review budget."""
    if should_stop():
        raise a.Interrupted("Stop requested before policy review")
    work = directory / (role + "-workspace")
    work.mkdir(exist_ok=True)
    schema = a.BASE / "schemas" / (role + ".json")
    template = (a.BASE / "templates" / (role + ".txt")).read_text(encoding="utf-8")
    prompt = directory / (role + ".prompt.txt")
    prompt.write_text(template.replace("{packet}", json.dumps(packet, ensure_ascii=False)), encoding="utf-8")
    output = directory / (role + ".result.json")
    events = directory / (role + ".events.jsonl")
    preset = a.agent_settings.select(cfg, role)
    argv = a.codex_access.command(cfg, work, preset=preset) + ["--skip-git-repo-check",
                           "-C", str(work), "--output-schema", str(schema),
                           "--output-last-message", str(output), "-"]
    a.write_json(directory / (role + ".invocation.json"), {"prompt_sha256": a.sha_file(prompt),
               "schema_sha256": a.sha_file(schema), "fresh": True, "sandbox": "read-only",
               "requested_model": preset["model"], "reasoning_effort": preset["reasoning_effort"]})
    try:
        code = a.run_owned(argv, cwd=work, stdin_path=prompt, stdout_path=events,
                         stderr_path=directory / (role + ".stderr.log"),
                         env=dict(a.child_environment(), PYTHONDONTWRITEBYTECODE="1"),
                         should_stop=should_stop, timeout=120)
    finally:
        with a.REGISTRY_LOCK:
            duplicate = a.register_observed(events, root, directory.name, role)
    if code or duplicate:
        raise a.AgencyError("Policy role failed or reused a thread")
    thread = a.parse_events(events)
    result = a.load_json(output)
    a.validate_schema(result, a.load_json(schema))
    if result.pop("request_id") != packet["request_id"]:
        raise a.AgencyError("Policy result belongs to another review")
    return result, thread


def maybe_review(a, cfg, root, should_stop):
    options = cfg.get("policy_evolution") or {}
    if options.get("enabled") is not True or not a.policies.due(root) or should_stop():
        return
    a.policies.begin_review(root)
    try:
        evidence = a.policies.evidence(root)
        if len(evidence) < 2 or len({e["outcome"] for e in evidence}) != 1:
            a.policies.no_change(root, "Insufficient recurring evidence")
            return
        request = a.uuid.uuid4().hex
        folder = root / "policy-reviews" / request
        folder.mkdir(parents=True)
        parent = a.policies.active(root)
        packet = {"request_id": request, "incumbent": parent, "evidence": evidence,
                  "allowed_settings": a.policies.DEFAULT, "bounds": a.policies.BOUNDS}
        proposal, proposer = policy_role(a, cfg, root, folder, "policy_propose", packet, should_stop)
        if not proposal["changes"]:
            a.policies.no_change(root, "Proposer requested no change")
            return
        changes = {}
        for row in proposal["changes"]:
            key, value = row["setting"], row["value"]
            if key in changes:
                raise ValueError("Duplicate policy setting")
            changes[key] = int(value) if key in a.policies.BOUNDS else value
        candidate = a.policies.proposal(parent, changes, proposal["rationale"],
                                      proposal["evidence"], proposal["metric"])
        critic, reviewer = policy_role(a, cfg, root, folder, "policy_critic",
            {"request_id": request, "incumbent": parent, "candidate": candidate, "evidence": evidence},
            should_stop)
        record = a.policies.review(root, candidate, critic, proposer, reviewer, environment=cfg["mode"])
        if (cfg["mode"] == "fixture" and options.get("allow_fixture_activation") is True
                and record["would_promote"] and not should_stop()):
            a.policies.activate(root, candidate["version"], environment="fixture", quiescent=True, enabled=True)
    except (ValueError, OSError, a.AgencyError, TimeoutError, a.Interrupted) as exc:
        a.policies.no_change(root, str(exc))


