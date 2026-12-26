# Operate and recover

Inspect the current status before resuming. Preserve the control directory, approved plan, requirements ledger, lifecycle state and evidence together. A checkpoint should record the source identity, plan hash, remaining requirements and next blocker.

After interruption, inspect the recorded job and reconcile it with the actual worker and lifecycle state. Resume the existing project when eligible. Keep blocked requirements visible and obtain any required approval before changing the plan.

The repository's canonical operations guide is `documentation/operations.md`.

## Operate the local service

Start the service in the product folder and leave it running. Use
`python -B supervisor/tools/supervisor.py status --json` from that same folder
to inspect readiness. Submit the full objective with `submit --objective TEXT`.
Use `--prepare-only` to stop after preparation. Use `--delegate` only when the
user has authorized local execution. Inspect the job with `job --id ID`.
Answer a pending question with `clarify --answer TEXT` and approve a reviewed
plan with `approve --sha256 HASH`. The lifecycle commands are `pause`,
`resume`, `stop` and `release-check`.

After a service restart, inspect status and the existing job before submitting
new work. Retain the control workspace and its approval and evidence records.

For a reviewed QA-only block, inspect the saved rejection and worker evidence, then use `python -B supervisor/supervisor/agency.py --config PROFILE qa-recover --task ID --acknowledge` at a reconciled boundary. Normal resume reruns incompatible verification. See the canonical operations guide for reviewed resource binding.

The stage-status command and Onboarding view show the recorded provisioning
operations, local restricted resource evidence and baseline outcomes.
Resource changes are reviewed against exact current input identities.
A final independent review that could not establish a proof may be requested
again through `qa-request`. A reviewed guest-selection timeout can be recovered
with the exact rejection hash and a bounded retry or reviewed visual
observation contract. Actual native observation and candidate-bound final QA
remain mandatory.
## Check continuation and reuse

A safe read-only QA timeout can continue within the approved task budget using a verified retained stage. Inspect the recorded reason and owner in the cycle status. Retained check duration is shown separately from fresh work.
