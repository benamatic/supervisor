# Operate and recover

Supervisor admits one original sprint at a time. Engineering proposes a scoped candidate and Independent QA exercises the approved criterion targets. Promotion and completion follow trusted, applicable evidence. An actual blocker pauses ordinary dispatch while bounded recovery or an operator response addresses the same operation.

## Inspect and control the current project

Use the same control anchor and installed release as the service. The CLI below assumes `$Control` identifies that anchor and the terminal is in the source checkout.

```powershell
python -B tools/supervisor.py status --workspace $Control --json
python -B tools/supervisor.py pause --workspace $Control
python -B tools/supervisor.py resume --workspace $Control
python -B tools/supervisor.py release-check --workspace $Control
```

Status reports recorded project progress, current obligations and the applicable gate disposition. Pause or stop requests prevent new cycles and request cancellation of owned work. Wait for the current owner to release its boundary before resuming. Use `stop` when deliberately ending the operation. After a service restart, inspect status and the current job before resuming.

The release check evaluates the current approved product scope. A zero exit code means the release gate is satisfied at the current evidence boundary. Approval, a model claim and an engineering check alone are insufficient for completion.

## Respond to a blocker

Inspect the active blocker and its request in the current status. If enabled, recovery uses bounded, named capabilities and measured readiness receipts before retrying the same operation. Correct only the authorized prerequisite. An explicit owner response is required when recovery asks for one.

For a blocker containing `user_request`, use the dashboard's current bound blocker request and nonsecret answer or resource-reference control. The CLI equivalent takes a response JSON with the exact request identities and a unique response ID. See [Commands and state](commands.md) for the fields.

```powershell
python -B tools/supervisor.py resolve-blocker --workspace $Control --response-file response.json
python -B tools/supervisor.py resume --workspace $Control
```

The response is recorded against the quiescent current operation and revalidated during normal continuation. Resume still depends on verified readiness and released ownership.

If a promotion or owned resource was interrupted, inspect the actual result and recorded journal, then acknowledge reconciliation through the direct profile command described in [Commands and state](commands.md). Preserve all source, approval, state and evidence records together.

## Project and release compatibility

Use the exact supported target and operator-owned resource. Review changes to the runtime binding, authority or product requirements before execution. Preserve independent QA evidence and its original identities. A prior pass can become inapplicable after a candidate or configuration changes.

Existing legacy v0.3.x profiles use their compatible pinned release. The v0.4.0 `migrate-v03` workflow explicitly inspects a quiescent legacy profile, reviews a conversion hash and transfers ownership only after approval. See [Commands and state](commands.md).

The repository's detailed operations guide is `documentation/operations.md`.
