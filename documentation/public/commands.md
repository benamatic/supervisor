# Commands and state

The local service runs on the Windows coordinator. Use the same product folder to discover its connection. The existing onboarding and agency commands remain available for direct operation.

The control workspace contains onboarding state, the approved plan and its hash, the requirements ledger, lifecycle records and evidence. Inspect the profile's configured paths for the authoritative locations. Keep credentials and endpoint discovery data private.

For precise command options see `documentation/reference/cli.md` and `documentation/reference/contracts.md` in the repository.

## Authoritative project records

Within the selected control workspace, inspect `agency/onboarding.json` for
intake progress, `agency/plan.json` and `agency/compiled/approval.json` for the reviewed
plan and its hash, and `agency/delegation-approval.json` for delegated authority
when present. The prepared profile is `agency/profile/project.json`. Read its
configured state, ledger and evidence paths for live execution records. Preserve
these together with source identity and native receipts. The service's discovery
credentials are local secrets.

For direct inspection use `python -B supervisor/agency.py --config PROFILE status`
and `python -B supervisor/agency.py --config PROFILE inspect` from the Supervisor
checkout. See [operations](operations.md) for recovery.

## Local service

From the product root, leave `python -B supervisor/tools/supervisor.py serve`
running. In another terminal in the same folder, use these commands as needed.

```powershell
python -B supervisor/tools/supervisor.py status --json
python -B supervisor/tools/supervisor.py submit --objective "Complete the roadmap" --delegate
python -B supervisor/tools/supervisor.py job --id JOB_ID
python -B supervisor/tools/supervisor.py clarify --answer "Your answer"
python -B supervisor/tools/supervisor.py approve --sha256 PLAN_HASH
python -B supervisor/tools/supervisor.py pause
python -B supervisor/tools/supervisor.py resume
python -B supervisor/tools/supervisor.py stop
python -B supervisor/tools/supervisor.py release-check
```

Submit with `--prepare-only` to prepare without launching engineering. Delegate
only when authorized. Use `--workspace PATH` to select the product folder.
Consult each command's `--help` for available options.
Submission, clarification and approval return a job ID. Use `job --id ID`
to inspect the result and any prerequisites.
Endpoint discovery is stored privately in `local-endpoint.json` within the
control workspace. Job records live under `local-jobs/`. The default control
workspace is under `LOCALAPPDATA/Supervisor/projects/` and is selected from
the product path. Preserve it when restarting.
