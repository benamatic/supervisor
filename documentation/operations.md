# Operations and recovery

## Observe and control a project

The normal v0.4.0 service is `tools/supervisor.py serve --workspace CONTROL`, or the matching installed launcher. Use the same existing control anchor and compatible release for all subsequent actions. Status projects current v2 state and final readiness. Keep the private operator link and service endpoint credentials out of public logs.

```powershell
python -B tools/supervisor.py status --workspace CONTROL --json
python -B tools/supervisor.py release-check --workspace CONTROL
```

The profile is operator-owned and points to the immutable approved contract and approval receipt, product source, state directory and bound runtime. Preserve those identities, pinned context, previous checkpoints, state, candidates, leases, evidence and applicable settings together. Protect backups as private project data.

The corresponding direct profile commands are useful for a read-only inspection without a running operator service.

```powershell
python -B supervisor/agency.py --config PROFILE status
python -B supervisor/agency.py --config PROFILE inspect
python -B supervisor/agency.py --config PROFILE release-check
```

For v2 these commands use the current project status and completion projection. A zero release-check exit code attests the approved project gate on current applicable evidence. A package inventory verification is a separate observation.

## Pause, stop and resume

```powershell
python -B tools/supervisor.py pause --workspace CONTROL
python -B tools/supervisor.py status --workspace CONTROL --json
python -B tools/supervisor.py resume --workspace CONTROL
```

Use `stop --workspace CONTROL` to request a stop. Both signals prevent new work and request cancellation of owned work. Wait for the current owner to exit before resuming. The source ownership lock excludes a second coordinator. After a service restart, inspect the current job and exact admitted profile. Resume the existing project.

The direct coordinator also accepts `pause`, `stop`, `resume` and `serve --resume` after `supervisor/agency.py --config PROFILE`. Continuous operation uses uncapped resume or serve. Reserve finite cycles for deliberately bounded experiments. A genuine blocker prevents ordinary new sprint dispatch.

## Reconcile uncertain effects

Inspect the actual source and recorded run, promotion journal, backup, worker or provider lease records when an owner or process might have been interrupted mid-effect. Resolve any actual uncertainty and wait for outstanding owned processes or leases to release before acknowledging reconciliation.

```powershell
python -B supervisor/agency.py --config PROFILE reconcile --acknowledge
python -B supervisor/agency.py --config PROFILE resume
```

Acknowledgement records the operator inspection and the controller checks the persisted boundaries. The command can reject unsafe recovery. Preserve locks, evidence and worker records. For native failures, see [native QA](native-qa.md).

## Bounded blocker recovery

Supervisor treats a measured implementation defect as repair of the owning original sprint. When a required operation cannot proceed because a resource is unavailable or a capability fails, it records a blocker and stops ordinary dispatch. Enabled recovery selects a bounded named action, retains the original scope and validates measured readiness before retrying the same operation with a new attempt. Exhaustion or disabled recovery leaves an actionable blocker.

A recovery request with status requiring user input includes an exact `blocker.user_request` in current project status. Inspect its stated prerequisite, affected original outcomes and expected impact. Verify that the requested action or resource is operator-authorized. Use the dashboard's current blocker response control when present, or copy the request identities into a nonsecret response document for the existing profile.

The exact response structure contains the following keys. Replace values with those from the current request and choose a unique response identifier.

```json
{
  "request_id": "CURRENT_REQUEST_ID",
  "blocker_id": "CURRENT_BLOCKER_ID",
  "contract_sha256": "CURRENT_CONTRACT_SHA256",
  "operation_id": "CURRENT_OPERATION_ID",
  "checkpoint_manifest_sha256": "CURRENT_CHECKPOINT_SHA256",
  "candidate_manifest_sha256": null,
  "response_id": "UNIQUE_OPERATOR_RESPONSE_ID",
  "answer_or_resource_ref": "AUTHORIZED_NONSECRET_ANSWER_OR_REFERENCE"
}
```

Copy the actual candidate digest if the request contains one, retaining null only if the request itself specifies null. Use protected resource references for credentials. The service expects these exact request identity fields and validates that the response is bounded. Record it using the dashboard's current bound blocker response or the existing authenticated workspace CLI.

```powershell
python -B tools/supervisor.py resolve-blocker --workspace CONTROL --response-file response.json
python -B tools/supervisor.py resume --workspace CONTROL
```

The direct alternative uses the exact admitted profile.

```powershell
python -B supervisor/agency.py --config PROFILE resolve-blocker --response-file response.json
python -B supervisor/agency.py --config PROFILE resume
```

The response receipt verifies the original request identity, current approval, checkpoint and quiescent ownership boundary. Readiness still requires the corresponding measured prerequisite check. A resource replacement uses an explicitly reviewed binding. Retain original blocker, candidate and operation identity, and respect the selected target.

Compatible nonsecret recovery knowledge may inform later recovery. A remedy is established by verification of the actual retry. Operator responses, unknown usage and unresolved prerequisites remain visible.

## Reviewed resource and objective changes

The v2 project profile binds the approved source, contract, state and runtime resources. To replace authorized execution resources, inspect the corresponding exact profile, contract digest, checkpoint and resource fingerprints and prepare the reviewed resource document. Use the existing entry point after ownership is quiescent.

```powershell
python -B tools/bind_execution.py --profile PROFILE --review REVIEW.json
```

The v2 binding path validates the approved criterion targets and resource hashes. It can reject a mismatched, unavailable or unregistered capability. Keep the source, contract and approval intact and resume normally when readiness is verified. See [execution](reference/execution.md) and [contracts](reference/contracts.md).

A validated technical ordering revision can preserve the approved original outcomes and accepted history. A changed objective, criterion or grant of authority requires separate review. Preserve immutable contracts and approval receipts.

An explicitly approved native observation uses the matching registered Windows or Linux provider, exact typed check or guest mapping and approved recipe. The ordinary local CLI path is available without a VM where its definition permits. The actual approved target governs the test. Windows and Linux application workloads are the focus of the next manual validation phase.

## Troubleshooting

| Symptom | Inspect and act |
| --- | --- |
| No local service | Start the compatible launcher with the actual existing control anchor. A direct profile status or release-check can inspect an approved project without the operator service. |
| No approved profile | Inspect the current intake/job and complete the exact review and approval. |
| Review rejected | Inspect the latest revision digest, validation and source/context identity. Apply a correction to the current review when needed, then explicitly approve the resulting hash. |
| Runtime or hash mismatch | Verify operator-owned pinned runtime, manifests and resources, then restore pinned inputs or prepare a reviewed resource binding. |
| Worker isolation or uncertain effect | Inspect recorded boundaries and reconcile released ownership. |
| Native QA unavailable | Inspect the exact criterion, approved check mapping, registered provider/build recipe, lease and readiness receipt. Restore the authorized capability and reverify. |
| Recovery needs user input | Inspect the bound request, record the nonsecret response and resume when readiness is verified. |
| Release pending | Review the final decision, current source and candidate, current ledger and independent evidence applicability. |
| Another coordinator active | Wait for ownership to release. Use normal pause or stop if authorized. |

## Legacy v0.3.x conversion

For an existing legacy profile, retain the compatible pinned release or explicitly inspect and transfer a quiescent profile. Use the old actual source and profile, its pinned installed/source release and a separate destination.

```powershell
python -B tools/supervisor.py migrate-v03 inspect --legacy-release PINNED_RELEASE --profile OLD_PROFILE --destination NEW_CONTROL
python -B tools/supervisor.py migrate-v03 migrate --legacy-release PINNED_RELEASE --profile OLD_PROFILE --destination NEW_CONTROL --approve REVIEW_HASH --transfer-ownership --legacy-service-stopped
python -B tools/supervisor.py migrate-v03 validate --legacy-release PINNED_RELEASE --destination NEW_CONTROL
```

Inspect the returned review and preserve the original requirements, acceptance targets, task lineage, exact source and old version. Unverifiable old claims remain pending. A reviewed rollback is available only for the compatible stopped imported checkpoint that has never dispatched v2 work. Preserve the original release and review.

```powershell
python -B tools/supervisor.py migrate-v03 rollback --legacy-release PINNED_RELEASE --profile OLD_PROFILE --destination NEW_CONTROL --approve REVIEW_HASH --acknowledge-ownership-return
```

Historical assertion-only plan migration, task-level QA recovery and v0.3.x checks retain their original context in the [pinned v0.3.13 operations guide](https://github.com/benamatic/supervisor/blob/v0.3.13/documentation/operations.md). The v0.4.0 controller uses the procedures above for its own profiles.
