"""Universal conversational intake and exact-reviewed approval."""
import argparse
import json
from pathlib import Path
import shutil
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def doctor(root):
    """Observe profile and pinned runtime readiness without launching any worker."""
    from supervisor import local_service, project_intake
    from supervisor.sprint_runtime import profile_inputs, config

    compatibility = local_service.compatibility_status(root)
    if compatibility:
        return compatibility, False
    host_tools = {name: bool(shutil.which(name)) for name in ("git", "codex")}
    profile = local_service.project_profile(root)
    if not profile.is_file():
        return {
            "status": "intake",
            "intake": project_intake.status(root),
            "host_tools": host_tools,
            "reason": "No approved project runtime is bound; capabilities are checked when assigned work needs them.",
        }, all(host_tools.values())
    try:
        document = local_service.read(profile)
        _, approval = profile_inputs(document)
        import project_runner
        runtime = config(document)
        project_runner.validate(runtime)
        if document.get("execution_worker"):
            project_runner.runtime(runtime)
        return {
            "status": "profile_verified",
            "profile": str(profile),
            "contract_sha256": approval["contract_sha256"],
            "host_tools": host_tools,
            "pinned_runtime": bool(document.get("execution_worker")),
            "reason": "Approved inputs and configured runtime pins verified. No execution or provider launched.",
        }, all(host_tools.values())
    except (OSError, ValueError, KeyError, TypeError, RuntimeError) as exc:
        return {"status": "blocked", "profile": str(profile), "reason": str(exc)}, False


def main():
    from supervisor import project_intake, local_service

    parser = argparse.ArgumentParser(
        description=__doc__,
        epilog="Legacy guided/delegated plan compilation and preparation require the profile's pinned v0.3.x release.",
    )
    parser.add_argument("--workspace", type=Path, default=Path.cwd(), help="Local intake control anchor")
    action = parser.add_mutually_exclusive_group(required=True)
    parser.add_argument("--name", "--project-name", dest="project_name", help="Required for new projects")
    action.add_argument("--objective", help="Conversational project request")
    action.add_argument("--clarification", "--answer", dest="clarification", help="Answer or correct the current review")
    action.add_argument("--approve", metavar="SHA256", help="Approve and start the exact reviewed contract")
    action.add_argument("--stage-status", action="store_true", help="Inspect the current intake or compatible legacy disposition")
    action.add_argument("--doctor", action="store_true", help="Read-only inspection of available and bound local runtime prerequisites")
    parser.add_argument("--location", "--source", dest="location", help="Optional local source root or HTTPS GitHub repository URL")
    parser.add_argument("--repository-ref")
    parser.add_argument("--attachment", action="append", default=[])
    parser.add_argument("--reference", action="append", default=[], help="Accessible nonsecret reference path or URL")
    parser.add_argument("--spec", help="Complete project specification reference")
    parser.add_argument("--handoff", help="Session context reference")
    parser.add_argument("--acceptance-matrix", help="Original requirement/criterion IDs and expected behavior")
    parser.add_argument("--intake-id")
    parser.add_argument("--reviewed-sha256")
    parser.add_argument("--runtime-profile", help="Operator-owned profile supplying compatible pinned runtime references")
    parser.add_argument("--editable-path", action="append", help="Approved relative editable path")
    parser.add_argument("--opaque-tracked-secrets", action="store_true",
                        help="Authorize fingerprinting tracked sensitive files without including their contents in planning evidence")
    parser.add_argument("--independent-qa", action="store_true", help="Require independent verification before delivery")
    parser.add_argument("--target-platform", choices=("windows", "linux"))
    parser.add_argument("--allowed-platforms", nargs="+", choices=("windows", "linux"))
    args = parser.parse_args()

    anchor = args.workspace.resolve(strict=True)
    root = local_service.control(anchor)
    if args.stage_status:
        result = local_service.compatibility_status(root) or project_intake.status(root)
    elif args.doctor:
        result, ready = doctor(root)
        print(json.dumps(result, ensure_ascii=False, indent=2))
        if not ready:
            raise SystemExit(1)
        return
    elif args.approve:
        result = project_intake.approve(root, args.intake_id, args.approve, runtime_profile=args.runtime_profile)
        if result["start_required"]:
            result["launch"] = local_service.lifecycle(anchor, "resume", {})
    elif args.clarification:
        from supervisor import onboarding_queue
        onboarding_queue.adopt(anchor, root)
        if onboarding_queue.active(root, args.intake_id) != anchor:
            raise ValueError("Another workspace owns the active onboarding task")
        result = project_intake.clarify(root, args.intake_id, args.clarification, args.reviewed_sha256)
    else:
        data = {
            "project_name": args.project_name, "objective": args.objective, "references": args.reference, "attachments": args.attachment,
            "opaque_tracked_secrets": args.opaque_tracked_secrets,
            "independent_qa": args.independent_qa,
        }
        for key, value in (
            ("location", args.location), ("repository_ref", args.repository_ref), ("spec", args.spec),
            ("handoff", args.handoff), ("acceptance_matrix", args.acceptance_matrix),
            ("runtime_profile", args.runtime_profile), ("target_platform", args.target_platform),
            ("allowed_platforms", args.allowed_platforms), ("editable_paths", args.editable_path),
            ("intake_id", args.intake_id),
        ):
            if value is not None:
                data[key] = value
        from supervisor import workspaces
        data = local_service.validate(data)
        workspaces.register(anchor)
        from supervisor import onboarding_queue
        result = onboarding_queue.submit_direct(anchor, data)
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
