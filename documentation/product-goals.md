# Product goals

Supervisor coordinates delivery through conversational intake and independently measured completion. The user supplies the intended objective, existing checkpoint if relevant, requirements, context and actual authority. Supervisor gathers missing information, presents a canonical review, executes eligible approved work, resolves concrete impediments and continues until the approved outcomes are complete or genuinely blocked.

Codex is the current execution engine. Later integrations aim to support other coding engines and harnesses under equivalent authority, worker and evidence boundaries.

## Responsibilities

| Owner | Responsibility | Source |
| --- | --- | --- |
| Session agent and operator | Supply the full objective and evidence, resolve consequential questions and approve the exact reviewed contract. | [User guide](user-guide.md) |
| Intake and investigation | Canonical contract, stable original outcome/criterion IDs, pinned context, feasibility and coverage for independent verification, precise prerequisites and review. | [project_intake](../supervisor/project_intake.py), [intake_assurance](../supervisor/intake_assurance.py) |
| Supervisor | Validation of Engineering plans, one active work unit, criterion tracking, state and ownership, evidence admission, promotion, steering, recovery and final decision. | [sprint_loop](../supervisor/sprint_loop.py), [sprint_state](../supervisor/sprint_state.py), [completion](../supervisor/completion.py) |
| Engineering | Roadmap, methodology, team handoffs, technical research, design, implementation and local verification within the assigned scope. Choose bounded internal tasks when needed. | [engineering](../supervisor/engineering.py), [engineering constitution](../supervisor/templates/engineering_constitution.md) |
| Independent QA | Actual approved criterion/target observations on the exact candidate through trusted execution and protected evidence. | [functional_qa](../supervisor/functional_qa.py), [observation_evidence](../supervisor/observation_evidence.py) |
| Temporary Recovery | Diagnose a concrete blocked operation, perform permitted corrective actions, measure readiness and request user input when needed. | [blocker_recovery](../supervisor/blocker_recovery.py) |

## Definition of success

Every approved outcome retains its identity and scope. Technical work stays within approved authority and the working candidate is independently verified. The deterministic coordinator alone owns progression and completion. Missing resources, unresolved intent, unavailable observations and genuine blocked operations remain visible. Ordinary local decisions can be delegated; consequential new product intent or authority needs reviewed approval.

Engineering applies the [constitution](../supervisor/templates/engineering_constitution.md) to deliver maximum required functionality with minimum necessary architectural complexity. The principles are included in the actual assignment prompt with a version and content digest. Independent QA measures approved behavior and explicit quality obligations. Model claims, candidate-owned checks or simulated effects cannot substitute for real independent observations of those obligations.

Keep the workflow simple, use the smallest sufficient implementation and observation method, and avoid standing reviews or unnecessary model calls. Provide more internal Engineering structure, continuation handoffs and independently measured checks when complexity calls for them. A validated technical ordering revision preserves original requirements, accepted history and one active work unit. A blocked operation retains its identity and pauses ordinary dispatch until a verified retry is possible.

## Current scope and later qualification

The immediate v0.4.0 goal is a usable core candidate for owner-led manual evaluation. Subsequent complex application qualification focuses on Windows and Linux VMs. Ordinary local projects remain provider-free where an applicable independent observation is available. Optional web, mobile and other provider code does not establish broader live support. The existing Docker-dependent demonstration and original snapshot milestone retain their authorization and acceptance evidence; core preparation does not require resuming them.

The [implementation status](implementation-status.md) records actual observations and unresolved boundaries. The [roadmap](roadmap.md) records future work including additional engine integration. [Architecture](architecture.md) and [sprint workflow](sprint-workflow.md) describe the current implementation.
