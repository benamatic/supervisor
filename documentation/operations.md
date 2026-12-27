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

## Reconcile uncertain effects

Inspect the relevant `state_dir/runs/cycle-*/` evidence, promotion journal, backup and worker or lease records. A promotion may have changed files before the checkpoint was recorded. Compare the actual source with the journal and resolve any uncertain changes before acknowledging reconciliation.

```powershell
python -B supervisor/agency.py --config PROFILE reconcile --acknowledge
python -B supervisor/agency.py --config PROFILE resume
```

Acknowledgement records the operator's inspection. The command checks recorded boundaries and can refuse unsafe recovery. Never remove locks, edit evidence or delete a worker record to force progress. An OS-held lock releases when its owner exits. For native failures see [native QA](native-qa.md).

## Plan revision

Preserve the original approved artifacts. Prepare and review a separate revision with the intended changed requirements and checks. `tools/migrate_plan.py` takes the existing profile, revision workspace and approved hash. Its assertion-only option requires unchanged requirements, tasks and test identities. Stop and reconcile the existing profile first. Inspect help and the migration output before resuming. A changed gate requires fresh applicable verification.

Linked repairs can reuse a protected test identity across assertion-only revisions after the runner verifies the retained migration chain and both approved suites. The current suite must execute and pass the same named tests. Other plan changes require fresh review.

Measured QA can route a criterion-specific candidate failure through bounded trusted reproduction even when the reviewer omits other criteria. Missing criteria cannot authorize acceptance. A retained engineering stage after this QA protocol failure is only a checked seed, and engineering and independent QA run again.

## Troubleshooting

| Symptom | Inspect and act |
| --- | --- |
| No eligible work | Inspect dependencies, prerequisites, task blocks and current requirement lifecycle. Unavailable work can coexist with other eligible work. |
| Plan rejected | Inspect onboarding progress and review feedback. Verify the full objective, IDs and registered evidence paths. Continue the same workspace if inputs remain unchanged. |
| Runtime or hash mismatch | Verify the operator-owned runtime and manifest. Restore the authorized pinned inputs or review a new profile. |
| Isolation failure | Check Windows AppContainer, job objects, permissions and recorded pending worker boundaries. Reconcile uncertain effects. |
| QA unavailable | Inspect the specific provider, build recipe, lease and latest receipt. Restore the authorized capability and reverify. |
| Release denied | Inspect `release-check` reason, current source, ledger, gate identity and final audit coverage. A prior pass may have become stale. |

### QA-only recovery

A deferred observation selection, collection or independent sufficiency failure
can retain a staged candidate and its verified compatible checks. Inspect the
cycle's `qa-checkpoint.json`, `staged-candidate.json`, local request diagnostics
and local verification rows. A subsequent compatible retry links the originating
cycle through `staged-reuse.json`; passing checks and exact local measurements
retain original evidence locations and hashes. An operator can reopen a reviewed
QA-only task block using `qa-recover --task ID --acknowledge` after stopping or
reconciling active ownership. Resume normally. See the
[execution reference](reference/execution.md#deferred-local-pytest-evidence).

A changed candidate can use earlier independently accepted criterion requests
as fresh regression-probe hints when the required definition and execution
configuration match the earlier verified receipts. The reviewer must measure
and assess the full criterion on the new candidate before it receives credit.

Historical omitted-local-observation failures are eligible for reviewed QA-only recovery. Keep the original rejection and task history. Inspect the current candidate and saved worker evidence before acknowledging recovery.

## Reviewed native plan migration

For a quiescent profile, use the reviewed plan migration command with `--native-policy PATH` when the new approved plan supplies native checks and the provider is already enrolled. The tool validates the plan and policy together before updating the profile. Preserve the migration records and resume through the normal service.
### Automatic QA continuation

Inspect the scheduler-owned continuation reason and original deadline in the cycle record. Resume normally if the service stopped. Operator-owned blocks, uncertain effects and exhausted allowances still require the recorded recovery action.
