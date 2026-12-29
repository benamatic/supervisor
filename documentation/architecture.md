# Architecture

## One v2 project runtime

Supervisor turns an objective into a reviewed contract, adopts an Engineering plan, executes one unit at a time, and verifies the delivered candidate. Python owns all admission, dispatch, promotion, recovery and completion decisions. Codex supplies bounded departmental reasoning.

```mermaid
flowchart TD
  I[Conversational intake] --> R[Canonical JSON and review]
  R -->|Exact approval| S[Single authoritative v2 state]
  S -->|Unplanned| A[Read-only Engineering proposal]
  A -->|Validate and adopt| S
  S -->|Adopted| E[One Engineering work unit]
  E --> P[Journaled promotion]
  Q[Independent candidate QA] -->|Measured defect| E
  Q -->|Evidence| F
  P --> S
  S -->|Actual block| B[Bounded recovery]
  B -->|Verified retry| S
  B -->|Unresolved| U[Operator prerequisite and response]
  U -->|Verified readiness and resume| S
  S -->|All units integrated| F[Final evaluator]
  F -->|Outstanding criteria| Q
  F -->|Late defect| E
  F -->|All proved| D[Completion record and delivery]
```

### Ownership

| Component | Responsibility |
| --- | --- |
| [project_intake](../supervisor/project_intake.py) and [intake_assurance](../supervisor/intake_assurance.py) | Submit, inspect an existing source, pin references, construct and revise a project contract, review consequential risks and admit exact approval. |
| [project_contract](../supervisor/project_contract.py) | Validate and canonicalize the v1 contract, enumerate original criterion/target identities and validate assignment/result identity. |
| [sprint_state](../supervisor/sprint_state.py) and [sprint_loop](../supervisor/sprint_loop.py) | Own the v2 state, one active claim, dependency ordering, durable events, retries, promotion and reconciliation. |
| [sprint_runtime](../supervisor/sprint_runtime.py) | Verify profile and approval inputs, bind stage/candidate identity, prepare trusted model invocations and exact receipt references. |
| [engineering](../supervisor/engineering.py) | Construct the bounded assignment, validate the report and capture the actual stage. Engineering decides technical approach within scope and the [constitution](../supervisor/templates/engineering_constitution.md). |
| [functional_qa](../supervisor/functional_qa.py) and [observation_evidence](../supervisor/observation_evidence.py) | Select, perform and verify independent observations. Trusted runtime executes valid requests and recomputes measured assertions. |
| [sprint_steering](../supervisor/sprint_steering.py) | Pure, measured corrective decisions for continuing, splitting and redesigning the same original sprint. |
| [blocker_recovery](../supervisor/blocker_recovery.py) | Temporary, bounded diagnosis and authorized recovery for a specific blocked operation. |
| [completion](../supervisor/completion.py) | Pure decision from the approved contract, current state and current applicable proof; final delivery and common status projection. |
| [local_service](../supervisor/local_service.py), [service_web](../supervisor/service_web.py) and [dashboard_data](../supervisor/dashboard_data.py) | Authenticated loopback control, operator jobs, browser UI and read-only projection. Service and direct CLI share the underlying project controller. |
| [migrate_v03](../supervisor/migrate_v03.py) | Reviewed conversion and ownership transfer from a verified compatible v0.3.13 installation. |

The existing source inventory, runner, source lock, isolated worker and provider primitives remain the trusted execution boundary.

### Contract, stage and evidence flow

1. Intake captures a goal, exact original requirement/criterion IDs, explicit targets, pinned context, constraints and authority in normalized canonical JSON. Risk-directed independent review can prepare an expectation oracle before approval. The operator approves the current contract hash; the receipt separately binds the rendered HTML, context and source identity.
2. Engineering proposes work units after approval. Supervisor validates exact criterion allocation before dispatch. Runtime constructs an operation/assignment binding and resolves operator-owned profile and runtime resources. The stage derives from the owned checkpoint or retained candidate. Every Engineering invocation receives the versioned constitution. Engineering may research, design, debug, use scoped internal child work and propose a validated scope-neutral ordering overlay.
3. The host measures actual stage bytes. New projects integrate Engineering checkpoints before final independent QA. Valid observation requests bind the candidate and exact criterion-target definitions. The host executes allowed commands or registered actions and retains recomputable effect evidence. Verified worker/provider teardown is part of admission.
4. The reviewed QA policy governs promotion of each measured candidate. A measured defect returns to the original sprint. A blocked operation freezes ordinary dispatch and can invoke bounded recovery. Safe retry retains the original operation with a new assignment/attempt. Interrupted ownership must reconcile first.
5. Completion checks approved criterion coverage and implementation dispositions, exact live delivery, compatible current criterion evidence and explicit protected or external gates. Missing proof requests QA; a defect requests repair. CLI and dashboard report the same decision.

### Boundaries

Product source, control/state roots, protected expected behavior, runtime, provider resources and credentials stay within their authorized ownership. Engineering writes only its scoped stage. QA operates on an exact candidate and isolated disposable environments. Scope or authority change requires a new review; technical sequencing change may use the current validated overlay.

The same host-driven workflow applies to ordinary and complex projects. Ordinary work does not require a VM or an extra standing architect, planner, review board or engine phase. Native effects require actual approved capability. Failed evidence remains visible and can be re-observed appropriately.

The immediate goal is a local core candidate for owner-led manual evaluation. Subsequent complex application work focuses on Windows and Linux VMs. Available web and other provider paths do not imply qualified platform coverage. Additional engine integration is deferred to v0.5.0.

See [sprint workflow](sprint-workflow.md), [contracts](reference/contracts.md), [execution](reference/execution.md), [module paths](reference/modules.md) and [implementation status](implementation-status.md).

## Historical v0.3.x reference

The material below describes the pinned v0.3.x workflow and historical evidence. Use that compatible release for legacy execution.


The [core continuity reference](core-continuity.md) describes the shared task
disposition, reviewed architectural recovery and independent proof boundaries.

## Components and boundaries

```mermaid
flowchart TD
  S[Session agent and client evidence] --> I[onboard and adoption]
  I --> P[Planning and independent review]
  P --> C[Approved plan and compiled profile]
  C --> A[agency coordinator]
  A --> E[Scoped engineering stage]
  E --> V[Protected checks and candidate QA]
  V -->|accepted| M[Journaled promotion]
  V -->|reproduced failure| R[Scoped break-fix]
  R --> A
  M --> L[Checkpoint and requirements ledger]
  L --> A
  L --> Q[Independent oversight]
  Q --> G[Final release gate]
  L --> G
  L --> D[Read-only dashboard projection]
```

The source tree remains the product. Operator-owned plans, profiles, pinned runtimes and state live outside editable product paths. The coordinator owns state writes and promotion. Model phases return structured results. Their claims are checked against source identities, scope, contracts and evidence. A trusted adapter runs in the coordinator process and must be reviewed as code.

## Intake and contract flow

`tools/onboard.py` resolves the control workspace and initializes kickoff artifacts. `tools/adoption.py` records objective, source and evidence hashes, inventories the source and coordinates planning and review. `tools/onboarding_plan.py` handles structured planning. `supervisor/approved_plan.py` renders the approved plan into deterministic files and verifies their contents against the plan hash. `tools/prepare.py` pins the runtime and creates the profile. Delegated approval also binds the authority and source identity.

An inventory can include uncommitted and untracked Git files. Text excerpts have separate limits and may be redacted or truncated. A path can be registered as evidence even if its full contents were not supplied. Intake rejects sensitive and linked files in the selected inventory. The source must remain unchanged during planning.

## Execution loop

```mermaid
stateDiagram-v2
  [*] --> Eligible
  Eligible --> Assigned
  Assigned --> Staged
  Staged --> Validating
  Validating --> Promoted: checks and required review pass
  Validating --> Failed: evidence fails
  Failed --> Eligible: bounded repair or retry
  Failed --> Blocked: unresolved prerequisite or budget
  Promoted --> Eligible: next task
  Promoted --> FinalReview: delivered floor verified
  FinalReview --> [*]: release gate passes
```

This is a conceptual view of the routed flow. Lifecycle events use the transitions defined in `supervisor/governance.py`. `routed.py` selects eligible integration and break-fix tasks and tracks requirement definitions. `concurrent_engineers.py` can prepare independent proposals in parallel while promotion remains serialized. `agency.py` fingerprints the source, invokes roles, runs checks and journals promotion. `project_runner.py` runs trusted protected assertions and launches isolated candidate commands.

## Evidence and QA

`change_qa.py` selects checks using actual changed paths and reviewed dependency boundaries. Full verification is the default. Targeted reuse requires pinned, complete mappings and valid original evidence. `qa_coverage.py` builds the criterion-level final index. `qa_oversight.py` schedules read-only audits, triages corroborated findings and checks release readiness. High-risk changes require synchronous independent review. Background reviews never write coordinator state directly.

Native QA adds an owned lease and provider boundary. The coordinator selects an approved check, resolves the candidate build, acquires a compatible environment, observes behavior and records a candidate-bound receipt. Desktop nodes or disposable VMs, mobile emulators or simulators, and web providers have different prerequisites. [Native QA](native-qa.md) covers enrollment and failure handling.

## Functional acceptance policy

Approved version-3 plans may select `qa_policy: functional-v1`. Engineering
promotion records implementation separately from independent functional
acceptance. The coordinator still enforces scope, source integrity, protected
commands and actual dependencies. Departments may delegate their own QA.

The existing Independent QA service tests the exact usable milestone or final
candidate against approved user outcomes. Implementation readiness permits
testing to start. Current independently observed native receipts establish
functional coverage. Release checks require complete current coverage and
resolved blocking findings. Legacy approved plans retain their previous policy
until a reviewed migration. See [execution](reference/execution.md) for the
record boundaries.

When trusted controls change, accepted matching task revisions can be checked
again against the current candidate and approved commands without dispatching
an implementation agent or Independent QA. The coordinator records current
implementation evidence through the normal promotion path. Reviewed task splits
may retain compatible evidence only when their committed migration preserves the
relevant controls. Changed definitions and unreviewed gates require revalidation.

## Ownership and recovery

The source ownership lock prevents simultaneous coordinators for the same source. The state directory holds checkpoints, cycle evidence, lifecycle storage and promotion journals. A crash can leave external effects uncertain. Inspect the journal and worker or lease records before acknowledging reconciliation. The dashboard reads a bounded projection and never authorizes promotion or release.

The observed rationale for protected assertions is to keep candidate-controlled code from defining its own acceptance verdict. The rationale for retained proof is reducing repeated checks when a reviewed dependency boundary is unchanged. Other historical choices are recorded in history; the rationale for every legacy restriction is not established.
