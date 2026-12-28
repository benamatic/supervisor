# Project workflows

Supervisor v0.4.4 uses the [sprint workflow](sprint-workflow.md) for one conversational intake, exact approval, continuous original sprint delivery, independent QA, optional Assisted QA and final acceptance.

## Submit one project objective

Start the local service from a reviewed Supervisor checkout or installed launcher, using an existing directory as a stable control anchor.

```powershell
$Control = 'G:/Work/control'
New-Item -ItemType Directory -Path $Control -Force
python -B tools/supervisor.py serve --workspace $Control
```

From the dashboard or a second terminal, provide the actual project request.

| Situation | Intake |
| --- | --- |
| New product or early idea | Submit the objective with optional `--spec PATH` |
| Existing local source and roadmap | Submit the objective with `--location PATH` and relevant references |
| Existing GitHub repository | Supply the canonical HTTPS GitHub repository URL in `--location`, with optional `--repository-ref` |
| Existing compatible v2 project | Inspect its original anchor/profile and resume from the recorded checkpoint |
| Existing v0.3.x project | Use its original compatible installed release or a separately reviewed `migrate-v03` conversion |

For a product elsewhere, use its actual source location. A new project can specify an empty or nonexistent product directory or let Supervisor allocate managed source storage. Repository cloning uses separate managed storage. Existing source investigation is read-only. A nested Supervisor checkout is excluded from the editable inventory when it belongs inside an adopted source. Product source and operator-controlled state must remain disjoint.

The session agent should read the full milestone, existing plan, checkpoint, issue ledger, acceptance matrix and relevant history before submission. Preserve every applicable requirement and acceptance outcome. Supply a concise nonsecret handoff carrying actual progress, constraints, available tooling and unresolved consequential intent. Resolve ordinary technical questions using the available project evidence.

```powershell
python -B tools/supervisor.py submit --workspace $Control --location "G:/Work/product" --name "My project" --objective "Complete the remaining product milestone" --spec "G:/Work/roadmap.md" --acceptance-matrix "G:/Work/acceptance.json" --handoff "G:/Work/handoff.md"
```

Use repeated `--reference PATH_OR_HTTPS_URL` and supported nonsecret `--attachment PATH` options for targeted evidence. Use the actual document paths and omit any optional input that does not exist. `--editable-path` narrows editable scope. The owner can state a Windows or Linux application target and use `--target-platform windows|linux`, or explicitly include the allowed platforms when supplied. A platform name alone does not imply a native guest requirement.

A separate pinned operator-owned execution profile can be supplied with `--runtime-profile PROFILE` at intake or approval. Review the actual requirement and native resource before dispatch. Ordinary local CLI behavior can use an applicable local observation. A criterion explicitly requiring native or desktop acceptance needs a compatible reviewed provider, exact selected check or typed guest binding, and ready recipe. The Windows and Linux native paths remain conditional on operator resources. See [native QA](native-qa.md).

## Review and explicitly approve

Submission returns a job ID. Use the same anchor to inspect it and the current project review.

```powershell
python -B tools/supervisor.py job --workspace $Control --id JOB_ID
python -B tools/supervisor.py status --workspace $Control --json
```

The canonical JSON contract is pinned to its SHA-256 and has an operator-readable HTML report. Check the original objective, outcome IDs, criterion targets, dependency ordering, constraints, source and authority. Review the complete meaningful scope, including quality obligations. Correct an existing revision by submitting its exact current review hash with the clarification.

```powershell
python -B tools/supervisor.py clarify --workspace $Control --intake-id INTAKE_ID --reviewed-sha256 REVIEW_HASH --answer "Also cover the described export case"
```

If intake is awaiting its first answer and has no review hash, supply the intake ID and answer. An edited review has a different hash. When the current contract accurately reflects the requested milestone, the operator explicitly approves that exact revision.

```powershell
python -B tools/supervisor.py approve --workspace $Control --intake-id INTAKE_ID --sha256 CURRENT_HASH
```

If needed, pass the actual approved `--runtime-profile PROFILE` with this command. In the dashboard use the optional target selector on intake and confirm the reviewed runtime profile at approval. The initial approval creates the operator-owned v2 profile and starts the ordinary authorized workflow. An already admitted approval can be replayed to inspect its existing admission identity without relaunching recorded work. Scope or authority changes require review. Preserve the reviewed contract and approval receipt.

The direct harness-facing route is `tools/supervisor.py onboard` with the same control anchor and `--objective`, `--clarification` or `--approve`, as well as `--stage-status` for inspection. It uses the same intake, review and admission boundary. The older mode-specific plan compiler belongs to its pinned v0.3.x workflow.

## Follow the original sprint workflow

One original sprint is active at a time. Engineering chooses an appropriate implementation strategy, guided by the [engineering constitution](../supervisor/templates/engineering_constitution.md), including bounded internal child work if warranted. It produces a staged candidate and implementation receipts. Independent QA chooses and measures observations for the approved criterion targets, using protected and appropriate provider checks when required. The controller decides promotion, repair, recovery and completion.

The normal service and dashboard project the same recorded state. Use the original control anchor for all lifecycle commands.

```powershell
python -B tools/supervisor.py status --workspace $Control --json
python -B tools/supervisor.py pause --workspace $Control
python -B tools/supervisor.py resume --workspace $Control
python -B tools/supervisor.py release-check --workspace $Control
```

In the dashboard select Supervisor for progress, controls and final readiness, and Engineering Teams or Independent QA for their respective views. Select recorded sprint details or evidence from an actual run. A targeted operator blocker request can appear in the current project view. Use [operations and recovery](operations.md) for the exact response and reconciliation procedures.

An eligible approved project may also execute from its printed profile path using its matching versioned release. These commands interpret the approved profile directly.

```powershell
python -B supervisor/agency.py --config PROFILE status
python -B supervisor/agency.py --config PROFILE serve --resume
```

Normal service and direct coordinator operation are alternative entry points into the same authoritative state. Keep one coordinator owner. Bounded cycles are appropriate only for deliberately scoped experiments. For continuous project execution use serve or uncapped resume, preserving all unresolved outcomes and stopping on an explicit operator request, verified completion or a concrete all-work blocker.

A zero `release-check` exit code means the approved project scope has current applicable final acceptance. The completion record identifies the delivered candidate and evidence. Prior scoped demonstration results hold only for their recorded configuration and product.

## Changes and recovery

Use the exact operator request when recovery needs input. A blocked operation holds its original identity while bounded recovery measures prerequisite readiness. Normal resume retargets the same operation when authorized and verified. An unavailable resource stays visible as a blocker. Approval or a staged result cannot establish missing acceptance.

The existing controller can admit a scope-neutral technical ordering revision while retaining original outcomes and accepted history. Current runtime resources can be replaced by an explicit reviewed binding. Neither authorizes a broader product requirement or external effect. Work needing changed product scope requires a new reviewed approval boundary.

Use [operations](operations.md) for paused projects, interrupted promotion, resource binding and v0.3.x migration. Preserve previous accepted work and the original owner-approved milestone, including pending live acceptance. Subsequent complex manual product testing focuses on Windows and Linux application workloads.
