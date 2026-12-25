# Project workflows

## Select the intake path

| Input | Workflow |
| --- | --- |
| Existing source and roadmap | `--mode adopt` with the actual source, objective and evidence |
| Supplied new-product specification | `--mode brief` with objective and specification |
| Early idea needing decisions | `--mode guided`, then `--discovery-turn TEXT` |
| Complete authored tasks and protected checks | `tools/prepare.py project` |

The session agent should read the full milestone, current checkpoint, issue ledger and acceptance matrix before invoking onboarding. Record constraints, permissions, available tooling and uncertainties in a concise nonsecret handoff. Resolve ordinary technical questions from the project. Ask the user about consequential missing intent or authority.

```powershell
python -B tools/onboard.py --workspace C:/Work/control --mode adopt --source C:/Work/product --objective 'Finish the supplied milestone' --spec C:/Work/roadmap.md --handoff C:/Work/handoff.md --delegate --runtime C:/SupervisorTools/python
```

Commands in this page assume the current directory is the Supervisor checkout. Paths are examples. `--delegate` authorizes scoped local review, approval and execution. Without it, inspect the generated plan and approve its exact hash. `--plan-only` stops delegated onboarding after compilation. An unavailable runtime or command can block launch even when planning succeeds.
A large approved assignment uses a fingerprinted packet reference when it
exceeds the inline model packet limit. Pending live acceptance is separated
from eligible locally testable implementation.

## Review and approve

Review `agency/plan.json` against the original objective and acceptance IDs. Inspect requirements, sprint dependencies, authorized scope, acceptance prerequisites and assumptions. Engineering and QA determine detailed files and checks during execution. From the control workspace, use the actual checkout path in place of `SUPERVISOR`.

```powershell
$Hash = (Get-FileHash ./agency/plan.json -Algorithm SHA256).Hash.ToLower()
python -B SUPERVISOR/tools/onboard.py --workspace . --approve $Hash --runtime C:/SupervisorTools/python
```

Approval compiles the reviewed artifacts. To prepare later, use `--prepare --runtime PATH`. Delegated workflows can continue with `--continue-onboarding --runtime PATH`. Add `--clarification TEXT` before plan approval when client input is required. Preserve the existing workspace and input records when continuing.

## Execute and inspect

Use the printed profile path. In the following examples `$Agency` is the path to `supervisor/agency.py` in the checkout and `$Profile` is the operator-owned `project.json`.

```powershell
python -B $Agency --config $Profile inspect
python -B $Agency --config $Profile serve --poll 15
```

Run the dashboard in a second terminal with `dashboard`. Use `status` for the checkpoint and `release-check` for a read-only completion decision. A zero release exit code means the current evidence satisfies the gate. `serve` polls for eligible work and exits when the release gate passes. `resume` runs until no work remains unless bounded by `--cycles N`. Use `pause` or `stop` from another terminal to request a cooperative stop. Explicitly restart a stopped service with `serve --resume`. On Windows, delegated launch and direct project execution detect a containing job and use breakaway before the coordinator takes ownership. If the containing job disallows breakaway, launch from an independent terminal.

## Changes and recovery

Do not edit compiled artifacts or approved plans in place. Their hashes are checked against the profile. Use a separately reviewed revision and the [migration workflow](operations.md). Preserve the existing state and evidence. A failed test, an unavailable provider or uncertain promotion can require investigation. The [operations guide](operations.md) explains reconciliation.

Simplified adoption carries explicitly requested desktop acceptance into the
approved plan and native QA profile. Supply a smoke-checked provider and its
approved build recipe through the operator commands configuration. For a
prepared profile missing a desktop recipe, use `--continue-onboarding
--commands-file PATH` with the original project commands and approved desktop
build and deployment configuration. The original pending acceptance is kept.
A smoke-checked desktop and restricted interactive test job must be ready on
the actual QA template before a live assignment is dispatched. Test selection
remains deferred to independent QA during execution. See
[Native QA](native-qa.md) for the guest lifecycle and evidence gate.
