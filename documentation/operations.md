# Operations and recovery

## Observe a profile

Run `python -B supervisor/agency.py --config PROFILE status` for recorded state and `inspect` for the current source identity, eligible work and bounded packet. Use `release-check` for the live, read-only completion gate. The dashboard is a projection of recorded state and can be stale. See [dashboard reference](reference/dashboard.md).

The profile points at separate source and state directories. Preserve the profile, approved plan, compiled artifacts, pinned runtime manifests, state, evidence and any agent settings together. Protect backups as potentially private project data. Do not expose raw logs or credentials in issues or handoffs.

## Stop and resume

```powershell
python -B supervisor/agency.py --config PROFILE pause
python -B supervisor/agency.py --config PROFILE status
python -B supervisor/agency.py --config PROFILE serve --resume
```

Use `stop` for a stop request. Both signals prevent new cycles and request cancellation of owned work. Wait for the owner to exit. A source ownership lock excludes a second coordinator. If the process crashed, inspect state and the affected cycle before restarting.

## When a live QA environment is unavailable

Keep the existing service running while you restore a missing desktop provider. The idle scheduler watches provider registration and can continue an eligible assignment in that same service. It verifies the staged candidate and build before reuse, then probes the live guest before QA chooses an interaction. Check the recorded blocker and retry status to see which prerequisite still needs attention. A measured product failure goes through engineering repair. If the service requests reconciliation, resolve that boundary before continuing.

See [guest readiness and scheduling](reference/execution.md#guest-readiness-and-scheduling) for the reuse and retry rules.

## Reconcile uncertain effects

Inspect the relevant `state_dir/runs/cycle-*/` evidence, promotion journal, backup and worker or lease records. A promotion may have changed files before the checkpoint was recorded. Compare the actual source with the journal and resolve any uncertain changes before acknowledging reconciliation.

```powershell
python -B supervisor/agency.py --config PROFILE reconcile --acknowledge
python -B supervisor/agency.py --config PROFILE resume
```

Acknowledgement records the operator's inspection. The command checks recorded boundaries and can refuse unsafe recovery. Never remove locks, edit evidence or delete a worker record to force progress. An OS-held lock releases when its owner exits. For native failures see [native QA](native-qa.md).

## Plan revision

Preserve the original approved artifacts. Prepare and review a separate revision with the intended changed requirements and checks. `tools/migrate_plan.py` takes the existing profile, revision workspace and approved hash. Its assertion-only option requires unchanged requirements, tasks and test identities. Stop and reconcile the existing profile first. Inspect help and the migration output before resuming. A changed gate requires fresh applicable verification.

## Troubleshooting

| Symptom | Inspect and act |
| --- | --- |
| No eligible work | Inspect dependencies, prerequisites, task blocks and current requirement lifecycle. Unavailable work can coexist with other eligible work. |
| Plan rejected | Inspect onboarding progress and review feedback. Verify the full objective, IDs and registered evidence paths. Continue the same workspace if inputs remain unchanged. |
| Runtime or hash mismatch | Verify the operator-owned runtime and manifest. Restore the authorized pinned inputs or review a new profile. |
| Isolation failure | Check Windows AppContainer, job objects, permissions and recorded pending worker boundaries. Reconcile uncertain effects. |
| QA unavailable | Inspect the specific provider, build recipe, lease and latest receipt. Restore the authorized capability and reverify. |
| Release denied | Inspect `release-check` reason, current source, ledger, gate identity and final audit coverage. A prior pass may have become stale. |
