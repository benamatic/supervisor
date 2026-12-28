# Module reference

The v0.4.0 paths are indexed by actual ownership. For source-linked interfaces see [coordinator and shared modules](core-modules.md), [native QA modules](native-modules.md), [onboarding and operator tools](tools-modules.md) and [tests and fixtures](tests.md). Historical v0.3.x source inventories are labeled where retained. See [file reference](files.md) for the current distribution.

## Main call paths

- Service and CLI: `tools/supervisor.py` routes service operations to `local_service` and the direct onboarding, agency, installer and migration commands to their owned entry points. `service_web` and `dashboard_data` use shared deterministic status.
- Intake and review: `project_intake.submit` investigates and pins source/reference context, proposes the canonical `project_contract` and prepares risk-directed independent coverage/expectations through `intake_assurance.prepare`. `project_intake.clarify` revises it; `project_intake.approve` binds the exact review hash, operator profile and compatible runtime before `sprint_loop.accept_project`.
- Execution: `agency.main` routes a current v2 profile into `sprint_loop.run`. `sprint_state` validates and commits the one logical state; `sprint_loop.next_action` decides progression. `sprint_runtime.Runtime.invoke` binds assignments, stages, constitution, process ownership and observed receipts. `engineering.make_assignment/execute` supplies scoped Engineering work.
- QA and delivery: `functional_qa.make_assignment/execute` chooses bounded independent checks; `project_runner`, trusted protected checks and `native_qa.integration` observe actual candidate behavior. `observation_evidence.verify_receipt/admit/compatibility` verifies evidence. `sprint_loop` admits results and promotes. `completion.evaluate/project_status` checks final delivery and proof and supplies current status.
- Corrections and blockers: `sprint_steering.advance_strategy` decides measured corrective interventions within the original sprint. `blocker_recovery.eligible/make_assignment/execute` operates on an actual stopped operation; `sprint_loop.resolve_blocker` admits exact operator response. `sprint_loop.reconcile` preserves existing process/source/lease ownership boundaries.
- Compatibility: `tools/migrate_v03.py` uses `migrate_v03.inspect/migrate/validate/rollback` for the explicitly reviewed quiescent compatible legacy transfer.

For data and state guarantees see [contracts](contracts.md), [schema fields](schema-fields.md) and [execution](execution.md).
