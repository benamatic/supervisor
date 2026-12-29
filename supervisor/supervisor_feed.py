"""Read-only sprint position and operator-facing assignment messages."""
import re

import governance
from dashboard_data import identifier, iso, obj, rows, stamp, text

ROLES = {"engineering": "Engineering", "qa": "Independent QA", "recovery": "QA recovery"}


def message(value):
    if not isinstance(value, str):
        return ""
    if re.search(r"-----BEGIN .*PRIVATE KEY-----", value):
        return "[Protected content omitted]"
    value = re.sub(r"(?i)\bbearer\s+\S+|https?://\S+[?#]\S+", "[redacted]", value)
    return text(value, 1600)


def exchange(reader, folder, binding, state):
    """Project structured fields only. No raw prompts, tool output or intermediate reasoning."""
    role = binding.get("department")
    aid = identifier(binding.get("assignment_id"))
    if not aid or role not in ROLES or any(not state.get(k) or binding.get(k) != state[k]
                                           for k in ("project_id", "contract_sha256")):
        return
    active = obj(state.get("active"))
    receipt = obj(obj(state.get("processed_results")).get(aid))
    running = active.get("assignment_id") == aid and active.get("kind") == role
    blocker = obj(state.get("blocker"))
    blocked = (blocker.get("assignment_id") == aid and blocker.get("department") == role
               and state.get("status") == "blocked")
    if not running and not receipt and not blocked:
        return
    assignment = obj(reader.state_file(folder, "department-assignment.json"))
    ref = obj(assignment.get("binding_ref"))
    path = folder/"assignment.json"
    if (ref.get("path") != str(path) or ref.get("sha256") != reader.cache[path][2]
            or any(assignment.get(k) != binding.get(k) for k in
                   ("assignment_id", "project_id", "contract_sha256", "department", "sprint_id", "operation_id", "purpose"))):
        return
    if binding.get("purpose") == "planning":
        body = "Plan the approved criteria. " + message(obj(assignment.get("contract")).get("objective"))
    elif role == "engineering":
        body = message(obj(assignment.get("instruction")).get("message"))
        goal = message(obj(assignment.get("sprint")).get("goal"))
        if goal and goal not in body:
            body = (body + " " + goal).strip()
    elif role == "qa":
        criteria = rows(assignment.get("criteria"))
        body = "\n".join(message(c.get("expected")) for c in criteria[:8])[:1800]
        if len(criteria) > 8:
            body += f"\n… and {len(criteria)-8} more criteria"
    else:
        body = message(obj(assignment.get("blocker")).get("reason"))

    def exchange_items():
        if not body:
            return
        item = dict(
            id=folder.name,
            role=ROLES[role],
            sprint=identifier(binding.get("sprint_id")),
            final=binding.get("purpose") == "final",
            sent=iso(stamp(binding.get("created_at"))),
            request=body,
            status="waiting" if running and not state.get("reconciliation_required") else "unavailable",
        )
        if blocked and not receipt:
            item.update(status="blocked", notice=message(blocker.get("reason")))
        if receipt:
            result = obj(reader.state_file(folder, "department-result.json"))
            if (
                result.get("assignment_id") == aid
                and governance.digest(result) == receipt.get("digest")
                and result.get("status") == receipt.get("disposition")
            ):
                item.update(
                    reply=message(result.get("summary")),
                    status=identifier(result.get("status")),
                    received=iso((folder / "department-result.json").stat().st_mtime),
                )
        return item

    return exchange_items()


def position(view, state):
    roadmap = {s["id"]:s for s in view.get("roadmap", [])}
    if not roadmap:
        return None
    ledger = view["sprints"]
    overlay = obj(view.get("execution_overlay"))
    order = overlay.get("ordered_sprint_ids") or list(roadmap)
    accepted = {sid for sid in order if ledger[sid]["disposition"] == "accepted"}
    deps = {sid:set(row.get("depends_on", [])) for sid,row in roadmap.items()}
    for edge in overlay.get("added_dependencies", []):
        deps[edge["sprint_id"]].add(edge["requires_sprint_id"])
    pending = obj(state.get("pending_operation"))
    active = obj(view.get("active"))
    sid = view.get("active_sprint_id") or pending.get("sprint_id") or obj(view.get("blocker")).get("original_sprint_id")
    upcoming = not sid and not active and not pending
    if not sid and len(accepted) < len(order) and pending.get("purpose") != "final":
        sid = next((s for s in order if s not in accepted and deps[s] <= accepted), None)
    item = ledger.get(sid, {})

    def check_position():
        checks = [c for c in view.get("criterion_projection", []) if not sid or c["sprint_id"] == sid]
        outcome_map = item.get("outcome_dispositions", {})
        progress = item.get("progress", {})
        return dict(
            id=sid,
            number=order.index(sid) + 1 if sid in order else None,
            total=len(order),
            accepted=len(accepted),
            goal=text(roadmap.get(sid, {}).get("goal"), 800),
            upcoming=upcoming and bool(sid),
            stage=item.get("disposition"),
            department=ROLES.get(active.get("kind") or pending.get("kind")),
            phase=active.get("phase"),
            started=active.get("started_at"),
            strategy=item.get("strategy"),
            repairs=progress.get("break_fix_rounds", 0),
            assignments=len(item.get("assignments", [])),
            outcomes=len(roadmap.get(sid, {}).get("outcomes", [])),
            implemented=sum(value == "implemented" for value in outcome_map.values()),
            passed=sum(c["ledger"]["status"] in ("passed", "owner_checked") for c in checks),
            checks=len(checks),
            blocked=message(obj(view.get("blocker")).get("reason")),
            final=len(accepted) == len(order) or pending.get("purpose") == "final",
        )

    return check_position()


def intake_history(root):
    """Display draft and review excerpts without treating proposals as accepted."""
    from dashboard_data import SnapshotReader
    from supervisor.intake_assurance import scope_digest
    reader = SnapshotReader(root)
    base = root/"agency"
    output = []
    try:
        iid = obj(reader.state_file(base, "current-intake.json")).get("intake_id")
        if not isinstance(iid, str) or not re.fullmatch("[0-9a-f]{32}", iid):
            return output
        folder = base/"intakes"/iid
        intake = obj(reader.state_file(folder, "intake.json"))
        if intake.get("intake_id") != iid:
            return output
        drafts = folder/"assurance-drafts"
        reviews = folder/"assurance-reviews"
        if any(p.resolve()!=p for p in (drafts,reviews)):
            return output
        known = {}
        for draft in sorted(drafts.glob("*/contract.json"))[:24]:
            digest = draft.parent.name
            if not re.fullmatch("[a-f0-9]{64}",digest):
                continue
            contract = reader.state_file(folder,"assurance-drafts",digest,"contract.json")
            if scope_digest(contract)!=digest:
                continue
            goals = [message(s.get("outcome", s.get("goal")))
                     for s in rows(contract.get("requirements", contract.get("roadmap")))[:8]]
            known[digest] = message(contract.get("objective"))
            output.append(dict(role="Onboarding", sprint="Intake", sent=None, received=iso(draft.stat().st_mtime),
                               request=message(intake.get("objective")),reply="\n".join(goals)[:1800],status="draft"))
        rejected = set()
        for n in range(1,4):
            rejection = obj(reader.state_file(folder,f"assurance-rejection-{n}.json"))
            if rejection:
                rejected.add(rejection.get("contract_sha256"))
        for path in sorted(reviews.glob("*.json"))[:24]:
            review = obj(reader.state_file(folder,"assurance-reviews",path.name))
            digest = review.get("scope_digest")
            if digest not in known or governance.digest(review)!=path.stem:
                continue
            findings = rows(review.get("findings"))
            body = "\n".join(f"{identifier(f.get('id')) or 'Finding'} · {message(f.get('invariant'))}"
                             for f in findings[:16])
            output.append(dict(role="Independent review",sprint="Intake",sent=None,received=iso(path.stat().st_mtime),
                               request=known[digest],reply=body[:2200] or "No findings recorded.",
                               status="review rejected" if digest in rejected else "review recorded"))
    except (KeyError, OSError, ValueError, TypeError, AttributeError):
        pass
    return sorted(output,key=lambda row:row["received"])
