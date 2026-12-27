# Architecture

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
