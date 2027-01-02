# Commands and state

Use the common v0.4.10 CLI with the same existing control anchor for a local service and all of its corresponding operations. The examples assume PowerShell, the Supervisor checkout and a `$Control` path already set.

## Local service commands

| Command | Purpose |
| --- | --- |
| `serve` | Start the loopback service and print an operator link |
| `operator-link` | Request another private operator link |
| `submit --name NAME --objective TEXT` | Submit new or existing product intake |
| `job --id JOB_ID` | Inspect an asynchronous submit, clarification or approval job |
| `status --json` | Inspect current service and project state |
| `clarify --intake-id ID --reviewed-sha256 HASH --answer TEXT` | Correct the displayed review |
| `approve --intake-id ID --sha256 HASH` | Admit and start the exact review |
| `pause`, `stop`, `resume` | Control the current coordinator |
| `qa-request` | Request an eligible outstanding independent observation |
| `resolve-blocker --response-file PATH` | Record a bound operator response |
| `release-check` | Evaluate current final acceptance |

```powershell
python -B tools/supervisor.py serve --workspace $Control
# In a second terminal:
python -B tools/supervisor.py status --workspace $Control --json
```

The installed equivalent is `python -B INSTALLATION/supervisor.py COMMAND --workspace PATH`. Use `COMMAND --help` for options. For a direct intake without the service, `tools/supervisor.py onboard` requires `--name` for new submissions and supports `--objective`, `--clarification`, `--approve`, `--stage-status` and `--doctor`.

## Authoritative project records

The service selects its control root from the anchor path, under `LOCALAPPDATA/Supervisor/projects/` on Windows. Inspect the returned control and profile paths to locate the actual project.

| Record relative to the control root | Purpose |
| --- | --- |
| `agency/current-intake.json` | Active intake identity |
| `agency/intakes/ID/intake.json` | Intake progress and current review digest |
| `agency/contracts/HASH/contract.json`, `review.html` | Immutable canonical contract and review |
| `agency/intakes/ID/approval.json` | Exact approval receipt |
| `agency/intakes/ID/profile/project.json` | Approved v2 runtime profile |
| `profile-binding.json` | Profile selected by the control service |
| `local-jobs/ID/` | Asynchronous local job records |

Read the profile's `source_root` and `state_dir` to find the authoritative product, version-2 `state.json`, bound run receipts, evidence, checkpoint and completion records. Preserve these together. Keep `local-endpoint.json` and operator links private.

## Operator responses

When a quiescent block has a `user_request`, copy the fields from that exact request into a response JSON. Include `request_id`, `blocker_id`, `contract_sha256`, `operation_id`, `checkpoint_manifest_sha256`, and `candidate_manifest_sha256` (including null when present). Add a unique `response_id` and a nonsecret `answer_or_resource_ref`. Submit it through `resolve-blocker`, then use normal resume after resolving the prerequisite. Use operator-owned resource references for secrets.

## Direct profile controls

Use the checkout path or the matching installed release path for `supervisor/agency.py`. The profile is the original approved v2 profile, including its pinned source and state paths.

```powershell
python -B supervisor/agency.py --config PROFILE status
python -B supervisor/agency.py --config PROFILE release-check
python -B supervisor/agency.py --config PROFILE reconcile --acknowledge
python -B supervisor/agency.py --config PROFILE resume
```

Reconciliation requires inspection of uncertain effects and released ownership before acknowledgement. Use the same profile for `serve --resume` or direct `resume` where a service is not needed. The normal browser dashboard is opened through `tools/supervisor.py serve`.

## Legacy migration

Continue an older profile on its compatible pinned release or inspect a reviewed v2 conversion.

```powershell
python -B tools/supervisor.py migrate-v03 inspect --legacy-release PINNED_RELEASE --profile OLD_PROFILE --destination NEW_CONTROL
```

A subsequent `migrate` requires the exact returned review hash with `--approve`, stopped legacy service with `--legacy-service-stopped` and explicit `--transfer-ownership`. Preserve original checkpoints and evidence. Review the detailed `documentation/sprint-workflow.md` in the repository before transferring ownership.
