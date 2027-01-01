# Supervisor workflow

## How a request becomes a verified build

The solid path shows a new dashboard project with Independent QA enabled. Dotted paths show conditional work and returns. Supervisor coordinates each handoff. The same approved criterion IDs follow the work from planning through the evidence ledger.

```mermaid
flowchart TD
    U[Owner] -->|Request, optional files, targets and permissions| I[Intake]
    I -. Existing source .-> X[Read-only investigation]
    X -. Inventory, workflows and unknowns .-> D[Draft contract]
    I -->|Pinned request and context| D
    D -->|Outcomes, criteria, constraints and targets| V[Supervisor checks scope and tool limits]
    V -->|Proposed scope and available observers| R[Independent feasibility and coverage review]
    R -. Concrete defect and affected IDs .-> D
    R -->|Coverage and required observations| A[Owner reviews exact contract]
    A -. Clarification or changed scope .-> D
    A -->|Approved fingerprint and authority| S[Supervisor]
    S -->|Verified request, contract and tool readiness| P[Engineering planner]
    T[Supervisor Python infrastructure] -->|Tool inventory, registration and limits| S
    P -->|Goals, criterion IDs, dependencies and feedback points| L[Supervisor assigns one unit]
    L -->|Request, delivery, outcomes, available tools and defects| E[Engineering]
    E -->|Staged candidate, delivery instructions and own checks| C[Supervisor verifies candidate]
    C -->|Ready without feedback due| M[Promote local checkpoint]
    C -. Engineering request or method checkpoint .-> H1[Independent QA feedback]
    H1 -. Read code or try one small test .-> H2[Supervisor records advisory result]
    H2 -. Concern or work still in progress .-> W[Supervisor checks active time and verified progress]
    W -. Continue, split or redesign within scope .-> E
    W -. Redesign stalled .-> Z[Hold with evidence]
    H2 -. Ready candidate reviewed .-> M
    H2 -. Missing prerequisite .-> H3[Feedback blocked]
    M -. More units .-> L
    M -->|Approved intent, integrated build and outstanding targets| Q[Independent final QA]
    Q -->|Chosen checks for the assigned targets| T
    T -->|Prepared environment, actions, readings and receipts| Q
    Q -->|Report, evidence references and judgment per target| B[Supervisor checks admitted report and evidence]
    B -. Product defect and reproduction .-> L
    B -. Missing proof or tool failure .-> H[QA recovery or explicit blocker]
    H -. Verified recovery for same operation .-> Q
    B -->|All final criteria, delivery and gates verified| F[Verified completion]
```

Promotion records a local checkpoint. It grants no independent acceptance. For a small single unit the planner can omit intermediate feedback, so QA tests the integrated build once. A partial or blocked result can never complete a verification-required contract. When a run contains both a measured defect and a missing check, Supervisor repairs the defect and keeps the missing obligation open.

## Default project handoffs

| Handoff | What the receiver needs | What Supervisor verifies |
|---|---|---|
| Onboarding to intake | Request, permitted source context, target and QA policy | Source identity, requested boundaries and pinned context |
| Investigation to intake | Existing projects only. Findings, unknowns, commands and path citations | Source and request binding, cited file hashes and whether facts were inferred |
| Draft to independent assessment | Requirements, targets, evidence and observer capabilities | Source coverage, findings, exact literals, required observations and scope digest |
| Review to planning | Authenticated approval, verified request and corrections, immutable contract and selected team | Review hash, contract hash, authority and project identity |
| Plan to coordinator | Ordered work units with goals describing approach and observability, dependencies, criterion IDs and feedback checkpoints | Every criterion allocated exactly once, every dependency earlier, original text and targets retained |
| Coordinator to builder | Verified request, current outcomes, constraints, delivery, effective paths, progress and defects. A multi-unit plan includes the roadmap | Scope, accepted dependencies, assignment, candidate and permissions |
| Builder to coordinator | Implemented or remaining outcomes, command IDs, checks, delivery and applicable continuation | Original events, results, released process, measured files and candidate identity |
| Engineering to QA through Supervisor | Staged build and relevant criteria. Engineering can name one criterion during work | Review is bound to this candidate. A code citation or focused observation supplies feedback only |
| Coordinator to independent final QA | Owner request and corrections, approved delivery and constraints, read-only candidate, assigned targets, required observations and tool readiness | Each reported pass must match an admitted final report, its measured results and the approved target on this candidate. Supervisor checks worker release and the independent judgment. |
| QA to coordinator | Passed, failed or blocked per target | Repair measured failures in the owning unit. Keep missing proof unverified. Recheck the integrated candidate before completion. |

Small working increments are the default. A single useful deliverable can be one unit.
Engineering chooses the implementation. A request for feedback on a unit triggers
independent QA before promotion when approved QA is on. The configured method's
checkpoint rules still apply. Engineering self-checks cannot grant acceptance.

The infrastructure snapshot separates the available tools from the evidence of a successful test. Registration tells Engineering what kind of environment can be prepared. Python handles staging and cleanup when the check needs it. A code review needs no worker. [Execution and evidence](reference/execution.md) describes these checks.

An unfinished candidate or requested revision returns to Engineering with the original work and QA concern. Supervisor checks elapsed Engineering time on every return. Feedback earns no acceptance credit and spends no final repair round. During a split or redesign, an improvement in verified coverage starts a fresh inactivity window. Repeating the same result leaves the clock running.

The default strategy counts distinct admitted failure rounds against a limit of
three. Separate Engineering failures, verified progress, stalls and time limits
also affect the decision. A split keeps the original scope. Ineffective
decomposition can trigger redesign, then a hold if progress still fails.
A redesign asks Engineering to diagnose the failure, compare alternatives using authorized resources and explain its choice against the original criteria. An unavailable observer or rejected report follows the blocker path. A test planning error retains its own diagnostic. Only a demonstrated capability gap is eligible for the older disclosure policy.

## Criteria and Engineering plans

A new project starts with a v2 contract defining success. Approval initializes one pending ledger entry per criterion and target. Supervisor dispatches a read-only Engineering planning assignment before any implementation. Engineering uses the [selected workflow](reference/agents.md) to group criteria into manageable units. One requirement may span several units. Simple requests can use one unit.

Supervisor requires every criterion exactly once, unique work IDs and dependencies on earlier units. A coverage error gets one correction attempt. A failed plan blocks implementation and can be retried with Resume. Adoption persists the plan and assignment identities atomically with ledger ownership. The existing serial coordinator calls these units sprints internally. Accepted work and active work stay fixed during order revisions. Engineering checkpoints leave criterion verification pending. Independent QA checks the integrated candidate, and a failure returns to the unit owning that criterion.

The dashboard preselects Independent QA. If the owner disables it, Engineering omits independent feedback checkpoints and Supervisor skips final QA. Engineering checks and promotion still apply.

### Feedback during Engineering

With Independent QA enabled, the planner marks feedback points with `user_feedback`. New Agile, Iterative, Scrum, Spiral and XP plans request feedback on each increment. Engineering can also set `feedback_criterion` to an assigned criterion ID when handing back a staged candidate, including during an unfinished unit. A scheduled checkpoint and a request on the same handoff produce a single review.

QA usually inspects the staged source and cites a real file and short excerpt. If running the program would help, QA can design one focused check against an assigned criterion using the normal restricted tools. A missing prerequisite stays blocked. A concern goes back to Engineering with the observation. An unfinished unit resumes its next step even after positive feedback. Only a ready candidate may move to a local checkpoint.

Supervisor records feedback separately. It gives no acceptance credit, supplies no owner decisions and cannot clear a final defect. An intermediate result cannot satisfy the final evidence reader, even for identical bytes. Final QA checks the integrated build against the complete approved criteria and observation requirements.

The historical policy below applies to existing v1 contracts.

## 0.4.4 policy for new reviews

[Final QA](infrastructure-042.md) follows integrated Engineering checkpoints. Supervisor owns the existing repair loop and its limits. Optional Assisted QA diagnoses blockers and proposes corrections for independent replay. Existing sprint acceptance contracts keep their checkpoint requirements. The earlier workflow below describes those contracts.

## Start a project

Start the local service from a Supervisor checkout. An existing directory acts as the control anchor. Product source and the service's managed control/state are separate.

```powershell
python -B tools/supervisor.py serve --workspace G:/Projects/control
```

Use the private, single-use operator dashboard link printed by the service, or run the commands below in another terminal while the service is running.

```powershell
python -B tools/supervisor.py submit --workspace G:/Projects/control --name "Reading list" --objective "Build a persistent reading list"
python -B tools/supervisor.py status --workspace G:/Projects/control
python -B tools/supervisor.py clarify --workspace G:/Projects/control --intake-id ID --reviewed-sha256 HASH --answer "Also accept a quoted title"
python -B tools/supervisor.py approve --workspace G:/Projects/control --intake-id ID --sha256 NEW_HASH
```

Omit the location for a new managed source, or submit an actual source directory or GitHub repository URL using `--location` (and optionally `--repository-ref`). Attachments and references are pinned to their measured identities. Use `--spec`, `--acceptance-matrix`, `--handoff`, repeated `--reference` and optional `--attachment` for the genuine milestone and context. Existing source is investigated read-only until exact approval. New sources receive a managed location or the explicitly reviewed destination. The workspace argument identifies the control anchor and does not grant source edit authority. Local data defaults to the user's application data location; the product source drive alone does not relocate managed state.

Review the current canonical JSON-derived HTML and its hash. A stale hash is rejected before project admission. Each correction requires its exact new approval. An unresolved consequential choice or missing required resource stays visible as a prerequisite. The optional `--runtime-profile` selects a compatible operator-owned runtime during submit or approval. It does not itself grant new project authority.

See [getting started](getting-started.md) and the [command reference](reference/cli.md) for `onboard`, `operator-link`, `job` and the installed launcher.

## Contract and authority

The five mandatory v1 contract fields are `schema_version`, `project`, `objective`, `roadmap` and `authority`. Each original sprint has stable outcome IDs and at least one demonstrable sprint criterion. Criteria have unique IDs and exact target definitions; later final criteria carry a reason for deferral. The original objective and authority remain immutable under the current approval.

Intake prepares a focused independent review of consequential risks and expectations when warranted. Coverage and oracle files are measured references bound to the proposed scope. The approval receipt links canonical contract bytes, HTML bytes, context and source identity. The v2 operator-owned profile binds that receipt to the source, state and optional reviewed resources. See [intake internals](reference/intake.md) and [contracts](reference/contracts.md).

## Execution and observed progress

Candidate outcome references use stage-relative files measured after worker release and checked again against the captured inventory. They establish file identity only. Executed checks still require separate evidence. The same measurement covers staged context updates, continuation notes about testing limitations, continuation references and build or run instructions. Relative build recipes must also match the delivered bytes. On resume, the recorded terminal message, assignment, released process and current bytes must reproduce the retained report before reuse. Otherwise a fresh Engineering assignment may be required.

On Windows without a configured execution worker, Engineering can use the running Supervisor CPython installation read-only for standard-library checks in its existing sandbox. Site packages are excluded. A configured worker takes precedence. Run test commands separately and preserve their exit code.

A partial candidate with an explicit continuation action and outcome evidence can reuse them as the next step. This preserves partial status and requires further Engineering work.

One original sprint is active at a time. Engineering receives the packaged [constitution](../supervisor/templates/engineering_constitution.md) version 1.0.0 in its assignment prompt. It decides technical approach, local verification and any bounded child work in the scoped stage. A normal sprint may deliver a candidate directly. More complex work can report progress, split proposals, continuation context or a technical ordering revision within the existing approved outcomes and authority.

The host measures stage bytes and creates exact candidate identity. Independent QA selects the least complex trusted observation sufficient for each assigned criterion. It may select bounded literal public commands, an approved protected check or a reviewed provider observation. Model assertions do not themselves establish accepted behavior. The host verifies actual measurements, receipt/target identity and released ownership. Journaled promotion requires independent acceptance of the actual unchanged staged candidate; actual built artifacts and closed tree manifests must match the inventory.

Corrective instructions remain with the original sprint. Defaults trigger a safe checkpoint and split after three distinct measured break-fix rounds, bounded active allowance or no-progress threshold. Ineffective decomposition can lead to behavior-first redesign. Escalation stays bounded and may block the exact operation. Engineering cannot add product scope during these internal changes.

```powershell
python -B tools/supervisor.py pause --workspace G:/Projects/control
python -B tools/supervisor.py resume --workspace G:/Projects/control
python -B tools/supervisor.py release-check --workspace G:/Projects/control
```

Use the raw profile path with `python -B supervisor/agency.py --config PROFILE resume` when operating directly on an admitted profile. Use explicit `reconcile --acknowledge` through that raw boundary when owned effects require reconciliation; resolve the real outstanding boundary first. `qa-request` asks the same coordinator for eligible outstanding QA after the boundary clears. Final evaluation verifies the exact live candidate, actual delivery and applicable criterion proof. It requests outstanding observations or routes a measured defect back to its owning sprint. Its completion record supplies CLI and dashboard status and delivery.

### Recovery

A genuine blocked operation pauses ordinary dispatch. The temporary Recovery role inspects the block using allowed diagnostic and corrective actions, then returns verified readiness or leaves the prerequisite visible. Successful verified retry uses the same original operation with a new assignment attempt. Measured compatible remedies can be retained without secrets. Recovery is bounded, optional and fail-closed.

If a user decision is requested, use the exact request identity and a nonsecret response file with `python -B tools/supervisor.py resolve-blocker --workspace CONTROL --response-file RESPONSE.json`. This records an operator response, not acceptance or automatic readiness. The response schema and resume mechanics are in [execution](reference/execution.md).

### Runtime and native targets

The ordinary provider-free local path uses the existing restricted worker and runner. Use reviewed explicit runtime pins for special platform or protected observation requirements. A Windows or Linux OS target alone can permit an appropriate host-local command; a requested desktop/native criterion requires a verified matching provider and typed native check. Current intake binds explicitly selected compatible Windows/Linux desktop recipes and exact typed guest checks, rejecting incomplete or mismatched selected native bindings before dispatch. Without a selected runtime profile the obligations can remain unbound and block QA when attempted. Actual observation remains necessary.

The source contains optional static-web and reviewed dynamic-service observation paths, including bounded same-origin data changes, controlled concurrency, restart and lease-owned persistent volumes. Local Supervisor dashboard operation requires no Docker. Broader web/Docker and other platform/provider qualification are deferred. The owner evaluates core workflow first and subsequent complex Windows/Linux workloads manually.

Operator-owned profile budgets, pinned runtime references and reviewed resource replacement are described in [contracts](reference/contracts.md) and [intake](reference/intake.md). Project usage records observed counters and explicit unknowns. A configured hard limit requires measurable enforcement.

## Existing v0.3.x profiles

Continue using a compatible installed release, or explicitly inspect and approve a stopped compatible v0.3.13 conversion. Preserve original source, profile and evidence. The converter requires a verified legacy release and exact review hash.

```powershell
python -B tools/supervisor.py migrate-v03 inspect --legacy-release PINNED_RELEASE --profile OLD_PROFILE --destination NEW_CONTROL
python -B tools/supervisor.py migrate-v03 migrate --legacy-release PINNED_RELEASE --profile OLD_PROFILE --destination NEW_CONTROL --approve REVIEW_HASH --transfer-ownership --legacy-service-stopped
python -B tools/supervisor.py migrate-v03 validate --legacy-release PINNED_RELEASE --destination NEW_CONTROL
python -B tools/supervisor.py migrate-v03 rollback --legacy-release PINNED_RELEASE --profile OLD_PROFILE --destination NEW_CONTROL --approve ROLLBACK_HASH --acknowledge-ownership-return
```

The migration keeps original obligation IDs and lineage, scopes, target obligations, protected checks and historical evidence. Unrevalidated observations remain pending. Rollback is an explicitly approved operation for a stopped imported checkpoint with matching original source/evidence that never dispatched v2 work. The v2 profile is disabled before returning ownership. Do not modify or restart the separately held snapshot project as part of the core candidate.

## Evidence scope

Earlier disposable runs observed reviewed intake, local Windows AppContainer persistence, measured CLI defects and repair, scoped provider observations, bounded steering and recovery, compatible remedy reload, disabled/manual recovery and copied legacy conversion. The focused current desktop intake-pin tests use isolated registration and no guest launch. These observations apply to their recorded candidates, configurations and targets. The current core package is intended for manual evaluation; full complex project qualification remains outstanding. See [implementation status](implementation-status.md) and [product goals](product-goals.md). Additional engines remain future v0.5.0 work.
