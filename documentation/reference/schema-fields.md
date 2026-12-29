# Schema field reference

## Current v2 boundary

The source schemas in [supervisor/schemas](../../supervisor/schemas/) define structural constraints. The coordinator checks additional semantic relationships. Required means required by that schema; an optional result field can become mandatory for a specific disposition. A digest reference is normally an exact `{path, sha256}` pair verified against the actual file. See [contracts](contracts.md) for authorization and [execution](execution.md) for receipt admission.

| Current schema | Principal fields and meaning |
| --- | --- |
| [project_contract_v2.json](../../supervisor/schemas/project_contract_v2.json) | New reviews contain `schema_version` 2, project, objective, requirements with acceptance criteria, authority and optional constraints, assumptions, prerequisites, unknowns and context. |
| [engineering_roadmap.json](../../supervisor/schemas/engineering_roadmap.json) | Ordered units with `id`, `goal`, `depends_on` and `criterion_ids`. The coordinator records the accepted proposal and workflow in `engineering_plan`. |
| [engineering_team.json](../../supervisor/schemas/engineering_team.json) | Methodology and ordered workflow of roles, responsibilities and phases. Conditional workflows carry unique step IDs, optional questions with yes/no destinations, and a revision limit. The [branch response](../../supervisor/schemas/engineering_branch.json) contains a boolean and an explanatory note. [Advice](../../supervisor/schemas/engineering_advice.json) contains a note and a change request flag. |
| [project_contract.json](../../supervisor/schemas/project_contract.json) | v1 `schema_version`, `project`, `objective`, `roadmap`, `authority`; optional context, constraints, assumptions, unknowns and prerequisites. Project has name, mode, current state, reviewed root and optional repository, checkpoint, delivery and assurance. A sprint has ID, goal, outcomes and optional earlier dependencies. Outcome has ID, description and acceptance list. |
| [approval_receipt.json](../../supervisor/schemas/approval_receipt.json) | Intake, project and request IDs, contract and rendered review SHA-256, source root and identity, context manifest SHA-256, approval actor/time. |
| [project_profile.schema.json](../../supervisor/schemas/project_profile.schema.json) | Literal profile version 2, project ID, source/state roots, exact hashed contract and approval references, enabled and protected permissions. Optional execution worker, toolchain, settings, protected/native QA, resource bindings, operation and department budgets, recovery/steering. |
| [intake_investigation.json](../../supervisor/schemas/intake_investigation.json) | Source ID, focus, findings, commands, unknowns and prerequisites; models investigate source without product edits. |
| [assignment_binding.json](../../supervisor/schemas/assignment_binding.json) | Assignment/project/operation IDs, contract digest, original sprint, attempt and parent assignment, department/purpose, baseline/candidate, exact criterion keys, authority digest, workspace root and creation time. |
| [engineering_assignment.json](../../supervisor/schemas/engineering_assignment.json) | Binding header, project, sprint, workspace, instruction. Optional environment, execution overlay and latest verified handoff reference. |
| [engineering_result.json](../../supervisor/schemas/engineering_result.json) | Result identity, status, summary, original outcome dispositions, checks; conditional candidate/delivery, failure/next step/blocker/split. Optional continuation, plan revision and context updates. |
| [functional_qa_assignment.json](../../supervisor/schemas/functional_qa_assignment.json) | Binding header, project, candidate, delivery, exact assigned criteria, test scope and optional prior QA/context. |
| [qa_observation_request.json](../../supervisor/schemas/qa_observation_request.json) | Result identity and bounded observations. These may specify local command steps and measured assertions, scoped browser/API actions, or an exact approved check ID. |
| [functional_qa_result.json](../../supervisor/schemas/functional_qa_result.json) | Result identity, summary/status and one result per assigned criterion-target, including observed behavior and receipt references; conditional reproduction/blocker. |
| [qa_observation.json](../../supervisor/schemas/qa_observation.json) | Measured observation identity, exact candidate/criterion/target definition, method and assertion request/hash, actual actions, environment/configuration, fixture, evidence and worker/provider refs, timestamps, measured status and released boundary; optional protected oracle references. |
| [blocker_recovery_assignment.json](../../supervisor/schemas/blocker_recovery_assignment.json) | Binding header, exact blocker, project/authorized capability scope, history, compatible knowledge references and limits. |
| [recovery_action_request.json](../../supervisor/schemas/recovery_action_request.json) | Bound action ID, allowed operation, target, arguments and evidence references. |
| [blocker_recovery_result.json](../../supervisor/schemas/blocker_recovery_result.json) | Result identity, status, diagnosis, measured actions/readiness; conditional retry, unresolved prerequisites or user request, optional underlying defect and proposed knowledge updates. |
| [recovery_knowledge.json](../../supervisor/schemas/recovery_knowledge.json) | Nonsecret causal signature and capability, supervisor version, platform, provider/toolchain/constraints identities, cause, remedy, measured outcome/evidence and optional verification time, origin and supersession. |
| [sprint_state.schema.json](../../supervisor/schemas/sprint_state.schema.json) | Literal version 2, project and contract, approval reference, generation, current status/checkpoint, active sprint, sprint and criterion ledgers, active/pending operation, blocker, processed results and reconciliation, completion and cycle. Optional execution overlay and usage. |
| [completion.json](../../supervisor/schemas/completion.json) | Project, contract and approval digests, state generation, candidate, verified delivery, sprint/outcome coverage, exact accepted criteria, integration/release proof and blockers/defects/reconciliation status. |
| [migration_receipt.json](../../supervisor/schemas/migration_receipt.json) | Project and legacy profile/state identities, new contract/approval, exact source mapping, retained evidence, unresolved requirements and migration time. |

### Key values

- Criteria retain original ID and expected behavior. Targets have a required platform field when present and optional capability. Supported schema platform labels include any, Windows, Linux, web, macOS, Android and iOS; a schema label does not establish an installed or qualified provider. Checkpoint is sprint or final. A final criterion requires a deferral reason.
- Engineering result status is `candidate_ready`, `in_progress`, `failed`, `blocked` or `split_proposed`. Original outcome status is `implemented`, `partial`, `remaining` or `blocked`. Valid stage capture, delivery, evidence or recovery fields are required according to disposition.
- QA result/observation status is `passed`, `failed` or `blocked`; QA observation method is local_command, component, api, browser or native. The host validates exact target/provider compatibility and recomputes measured truth.
- Recovery status is `retry_ready`, `unresolved` or `needs_user`. Readiness requires trusted evidence and a same-operation continuation. Knowledge is verified, failed or unresolved.
- v2 state status is idle, running, paused, stopped, interrupted, blocked or completed. Sprint disposition is ready, engineering, awaiting_qa, accepted, repair or blocked. Criterion disposition is pending, passed, failed, blocked or deferred. Logical operation kind is engineering, qa, promote, final_evaluate or recovery.

The persisted v2 execution overlay can revise technical order and add validated earlier dependencies while retaining the original approved roadmap. It has its own revision, exact contract digest and proposal reference. Usage events are deduplicated by identity and distinguish known, partial and unknown observations.

See [project_contract.validate_contract](../../supervisor/project_contract.py), [sprint_state.validate](../../supervisor/sprint_state.py), [engineering.validate_result](../../supervisor/engineering.py), [functional_qa](../../supervisor/functional_qa.py), [observation_evidence](../../supervisor/observation_evidence.py) and [blocker_recovery.validate_readiness](../../supervisor/blocker_recovery.py) for semantic enforcement.

## Historical v0.3.x reference

The material below describes the pinned v0.3.x workflow and historical evidence. Use that compatible release for legacy execution.


The source schemas define structural constraints. The coordinator and plan compiler enforce additional semantic rules. Required means required by that schema, and optional fields can still be required by a particular workflow. Paths below use `[]` for array items.

## [engineer.json](https://github.com/benamatic/supervisor/blob/v0.3.13/supervisor/schemas/engineer.json)

Structured Codex response schema.

| Field | Type or allowed values | Required | Constraints |
| --- | --- | --- | --- |
| `changes` | array of string | yes |  |
| `tests` | array of string | yes |  |
| `hypothesis` | string | yes |  |
| `discoveries` | array of object | yes |  |
| `discoveries[].summary` | string | yes |  |
| `discoveries[].evidence` | array of string | yes |  |
| `discoveries[].scope` | array of string | yes |  |
| `discoveries[].criteria` | array of string | yes |  |
| `discoveries[].basis` | enum candidate, canonical | yes |  |
| `binding` | object | yes | additionalProperties=False |
| `binding.run_id` | string | yes |  |
| `binding.attempt_id` | string | yes |  |
| `binding.task_id` | string | yes |  |
| `binding.policy` | string | yes |  |
| `binding.contract_hash` | string | yes |  |
| `binding.source_id` | string | yes |  |
| `binding.tree_id` | string | yes |  |
| `binding.candidate_id` | string | yes |  |

## [lifecycle-event.schema.json](../../supervisor/schemas/lifecycle-event.schema.json)

Supervisor lifecycle event version 1

| Field | Type or allowed values | Required | Constraints |
| --- | --- | --- | --- |
| `version` | const 1 | yes |  |
| `id` | string | yes | pattern=^[a-f0-9]{64}$ |
| `at` | string | yes |  |
| `previous` | string or null | no |  |
| `hash` | string | no | pattern=^[a-f0-9]{64}$ |
| `event` | enum legacy_import, transition, phase_started, phase_finished, discovery, repair_admitted | yes |  |
| `run_id` | string | no |  |
| `task_id` | string | no |  |
| `attempt_id` | string | no |  |
| `from` | string or null | no |  |
| `to` | enum assigned, executing, validating, prepared, transferred, accepted, failed, blocked, quarantined, interrupted | no |  |

## [plan.json](https://github.com/benamatic/supervisor/blob/v0.3.13/supervisor/schemas/plan.json)

Structured Codex response schema.

| Field | Type or allowed values | Required | Constraints |
| --- | --- | --- | --- |
| `task_id` | string | yes |  |
| `hypothesis` | string | yes |  |
| `binding` | object | yes | additionalProperties=False |
| `binding.run_id` | string | yes |  |
| `binding.attempt_id` | string | yes |  |
| `binding.task_id` | string | yes |  |
| `binding.policy` | string | yes |  |
| `binding.contract_hash` | string | yes |  |
| `binding.source_id` | string | yes |  |
| `binding.tree_id` | string | yes |  |
| `binding.candidate_id` | string | yes |  |

## [policy_critic.json](https://github.com/benamatic/supervisor/blob/v0.3.13/supervisor/schemas/policy_critic.json)

Structured Codex response schema.

| Field | Type or allowed values | Required | Constraints |
| --- | --- | --- | --- |
| `request_id` | string | yes |  |
| `verdict` | enum review, reject | yes |  |
| `alternative` | string | yes |  |
| `benefit` | string | yes |  |
| `risk` | string | yes |  |

## [policy_propose.json](https://github.com/benamatic/supervisor/blob/v0.3.13/supervisor/schemas/policy_propose.json)

Structured Codex response schema.

| Field | Type or allowed values | Required | Constraints |
| --- | --- | --- | --- |
| `request_id` | string | yes |  |
| `changes` | array of object | yes |  |
| `changes[].setting` | enum history_limit, context_mode, phase_seconds, repair_limit | yes |  |
| `changes[].value` | string | yes |  |
| `rationale` | string | yes |  |
| `evidence` | array of string | yes |  |
| `metric` | enum packet_bytes | yes |  |

## [preflight.json](https://github.com/benamatic/supervisor/blob/v0.3.13/supervisor/schemas/preflight.json)

Structured Codex response schema.

| Field | Type or allowed values | Required | Constraints |
| --- | --- | --- | --- |
| `verdict` | enum accept, reject | yes |  |
| `finding_ids` | array of string | yes |  |
| `rationale` | string | yes |  |
| `scope_map` | array of object | yes |  |
| `scope_map[].path` | string | yes |  |
| `scope_map[].finding_ids` | array of string | yes |  |
| `scope_map[].reason` | string | yes |  |
| `binding` | object | yes | additionalProperties=False |
| `binding.run_id` | string | yes |  |
| `binding.attempt_id` | string | yes |  |
| `binding.task_id` | string | yes |  |
| `binding.policy` | string | yes |  |
| `binding.contract_hash` | string | yes |  |
| `binding.source_id` | string | yes |  |
| `binding.tree_id` | string | yes |  |
| `binding.candidate_id` | string | yes |  |

## [qa.json](https://github.com/benamatic/supervisor/blob/v0.3.13/supervisor/schemas/qa.json)

Structured Codex response schema.

| Field | Type or allowed values | Required | Constraints |
| --- | --- | --- | --- |
| `status` | enum pass, fail, blocked | yes |  |
| `finding_ids` | array of string | yes |  |
| `rationale` | string | yes |  |
| `binding` | object | yes | additionalProperties=False |
| `binding.run_id` | string | yes |  |
| `binding.attempt_id` | string | yes |  |
| `binding.task_id` | string | yes |  |
| `binding.policy` | string | yes |  |
| `binding.contract_hash` | string | yes |  |
| `binding.source_id` | string | yes |  |
| `binding.tree_id` | string | yes |  |
| `binding.candidate_id` | string | yes |  |

## [repair.json](https://github.com/benamatic/supervisor/blob/v0.3.13/supervisor/schemas/repair.json)

Structured Codex response schema.

| Field | Type or allowed values | Required | Constraints |
| --- | --- | --- | --- |
| `finding_ids` | array of string | yes |  |
| `changes` | array of string | yes |  |
| `tests` | array of string | yes |  |
| `hypothesis` | string | yes |  |
| `binding` | object | yes | additionalProperties=False |
| `binding.run_id` | string | yes |  |
| `binding.attempt_id` | string | yes |  |
| `binding.task_id` | string | yes |  |
| `binding.policy` | string | yes |  |
| `binding.contract_hash` | string | yes |  |
| `binding.source_id` | string | yes |  |
| `binding.tree_id` | string | yes |  |
| `binding.candidate_id` | string | yes |  |

## [requirements-ledger.schema.json](../../supervisor/schemas/requirements-ledger.schema.json)

Supervisor requirements ledger version 2

| Field | Type or allowed values | Required | Constraints |
| --- | --- | --- | --- |
| `version` | const 2 | yes |  |
| `active` | object | yes | map values: ref #/$defs/definition |
| `history` | object | yes | map values: object |
| `verification` | object | yes | map values: object |
| `lifecycle` | object | yes | map values: enum planned, open, delivered, regressed, superseded |
| `$defs.definition.id` | string | yes |  |
| `$defs.definition.text` | string | yes |  |
| `$defs.definition.version` | string | yes |  |
| `$defs.definition.origin` | enum spec, task | yes |  |
| `$defs.definition.invariant` | boolean | no |  |

## [research.json](https://github.com/benamatic/supervisor/blob/v0.3.13/supervisor/schemas/research.json)

Structured Codex response schema.

| Field | Type or allowed values | Required | Constraints |
| --- | --- | --- | --- |
| `sources` | array of object | yes |  |
| `sources[].path` | string | yes |  |
| `sources[].observation` | string | yes |  |
| `recommendation` | string | yes |  |
| `binding` | object | yes | additionalProperties=False |
| `binding.run_id` | string | yes |  |
| `binding.attempt_id` | string | yes |  |
| `binding.task_id` | string | yes |  |
| `binding.policy` | string | yes |  |
| `binding.contract_hash` | string | yes |  |
| `binding.source_id` | string | yes |  |
| `binding.tree_id` | string | yes |  |
| `binding.candidate_id` | string | yes |  |

## [review.json](https://github.com/benamatic/supervisor/blob/v0.3.13/supervisor/schemas/review.json)

Structured Codex response schema.

| Field | Type or allowed values | Required | Constraints |
| --- | --- | --- | --- |
| `findings` | array of object | yes |  |
| `findings[].id` | string | yes |  |
| `findings[].severity` | enum critical, high, medium, low | yes |  |
| `findings[].location` | string | yes |  |
| `findings[].expected` | string | yes |  |
| `findings[].actual` | string | yes |  |
| `findings[].repro` | string | yes |  |
| `findings[].scope` | string | yes |  |
| `discoveries` | array of object | yes |  |
| `discoveries[].summary` | string | yes |  |
| `discoveries[].evidence` | array of string | yes |  |
| `discoveries[].proposed_scope` | array of string | yes |  |
| `binding` | object | yes | additionalProperties=False |
| `binding.run_id` | string | yes |  |
| `binding.attempt_id` | string | yes |  |
| `binding.task_id` | string | yes |  |
| `binding.policy` | string | yes |  |
| `binding.contract_hash` | string | yes |  |
| `binding.source_id` | string | yes |  |
| `binding.tree_id` | string | yes |  |
| `binding.candidate_id` | string | yes |  |

## [routed_qa.json](https://github.com/benamatic/supervisor/blob/v0.3.13/supervisor/schemas/routed_qa.json)

Structured Codex response schema.

| Field | Type or allowed values | Required | Constraints |
| --- | --- | --- | --- |
| `status` | enum pass, fail, blocked | yes |  |
| `local_requests` | array of object | yes | One request per outstanding criterion, with grouped explicit assertions when needed. |
| `local_requests[].requirement_id` | string | yes | Required outstanding ID. |
| `local_requests[].argv` | array of string | yes | Pinned command and explicit candidate entry point or selected pytest file/node IDs. |
| `local_requests[].cwd` | string | yes | Candidate-relative working directory. |
| `local_requests[].exit_code` | integer | yes | Expected command exit. |
| `local_requests[].operator` | equal, contains | yes | Expected log assertion. |
| `local_requests[].expected` | string | yes | Nonempty assertion value. |
| `local_requests[].rationale` | string | yes | Assertion scope and relevance. |
| `criteria` | array of object | yes |  |
| `criteria[].id` | string | yes |  |
| `criteria[].status` | enum pass, fail, blocked | yes |  |
| `criteria[].evidence` | array of string | yes |  |
| `criteria[].rationale` | string | yes |  |
| `findings` | array of object | yes |  |
| `findings[].summary` | string | yes |  |
| `findings[].evidence` | array of string | yes |  |
| `findings[].scope` | array of string | yes |  |
| `findings[].criteria` | array of string | yes |  |
| `findings[].basis` | enum candidate, canonical | yes |  |
| `findings[].requirement_ids` | array of string | yes |  |
| `evidence_sha256` | string | yes |  |
| `binding` | object | yes | additionalProperties=False |
| `binding.run_id` | string | yes |  |
| `binding.attempt_id` | string | yes |  |
| `binding.task_id` | string | yes |  |
| `binding.policy` | string | yes |  |
| `binding.contract_hash` | string | yes |  |
| `binding.source_id` | string | yes |  |
| `binding.tree_id` | string | yes |  |
| `binding.candidate_id` | string | yes |  |

## [state.schema.json](../../supervisor/schemas/state.schema.json)

Supervisor state version 1

| Field | Type or allowed values | Required | Constraints |
| --- | --- | --- | --- |
| `version` | const 1 | yes |  |
| `status` | enum idle, running, paused, stopped, interrupted, blocked, no_work | yes |  |
| `cycle` | integer | yes | minimum=0 |
| `generation` | integer | yes | minimum=0 |
| `checkpoint` | ref #/$defs/identity or null | yes |  |
| `attempts` | object | yes | map values: array of object |
| `decisions` | array of object | yes |  |
| `decisions[].outcome` | const "accepted" | yes |  |
| `decisions[].checkpoint` | ref #/$defs/identity | yes |  |
| `rejections` | array of object | no |  |
| `rejections[].outcome` | const "rejected" | yes |  |
| `rejections[].reason` | string | yes |  |
| `task_blocks` | object | yes | map values: object |
| `last_result` | object or null | yes |  |
| `active` | object or null | yes |  |
| `reconciliation_required` | boolean | yes |  |
| `yield_sha256` | string or null | yes |  |
| `queue` | object | yes |  |
| `queue_dispatch` | object | no |  |
| `queue_dispatch.queue` | enum integration, break-fix | yes |  |
| `queue_dispatch.count` | integer | yes | minimum=1; maximum=3 |
| `task_revisions` | object | no | map values: object |
| `engineering_claims` | object | no | map values: object |
| `routed_task_status` | object | no | map values: object |
| `routed_tasks` | object | no | map values: object |
| `$defs.identity.candidate_id` | string | yes | minLength=1 |
| `$defs.identity.source_id` | string | yes | pattern=^[0-9a-f]{64}$ |
| `$defs.identity.tree_id` | string | yes | pattern=^[0-9a-f]{64}$ |

## [synthesize.json](https://github.com/benamatic/supervisor/blob/v0.3.13/supervisor/schemas/synthesize.json)

Structured Codex response schema.

| Field | Type or allowed values | Required | Constraints |
| --- | --- | --- | --- |
| `task_id` | string | yes |  |
| `action` | enum repair, verify, defer | yes |  |
| `finding_ids` | array of string | yes |  |
| `hypothesis` | string | yes |  |
| `rationale` | string | yes |  |
| `binding` | object | yes | additionalProperties=False |
| `binding.run_id` | string | yes |  |
| `binding.attempt_id` | string | yes |  |
| `binding.task_id` | string | yes |  |
| `binding.policy` | string | yes |  |
| `binding.contract_hash` | string | yes |  |
| `binding.source_id` | string | yes |  |
| `binding.tree_id` | string | yes |  |
| `binding.candidate_id` | string | yes |  |

## [task-contract.schema.json](../../supervisor/schemas/task-contract.schema.json)

Supervisor task contract version 1

| Field | Type or allowed values | Required | Constraints |
| --- | --- | --- | --- |
| `version` | const 1 | yes |  |
| `run_id` | string | yes | minLength=1 |
| `attempt_id` | string | yes | minLength=1 |
| `task_id` | string | yes | minLength=1 |
| `objective` | string | yes | minLength=1 |
| `baseline` | object | yes | additionalProperties=False |
| `baseline.source_id` | string | yes |  |
| `baseline.tree_id` | string | yes |  |
| `baseline.candidate_id` | string | yes |  |
| `scope` | array of string | yes | minItems=1; uniqueItems=True |
| `resources` | array of enum stage, independent_validation, read_only_references | yes | uniqueItems=True |
| `acceptance` | array of string | yes | minItems=1 |
| `acceptance_id` | string | yes | minLength=1 |
| `acceptance_sha256` | ref #/$defs/hash | yes |  |
| `policy` | string | yes | minLength=1 |
| `budgets` | object | yes | additionalProperties=False |
| `budgets.phase_seconds` | integer | yes | minimum=1; maximum=600 |
| `budgets.task_seconds` | integer | yes | minimum=1; maximum=7200 |
| `budgets.model_calls` | integer | yes | minimum=1; maximum=64 |
| `budgets.repair_attempts` | integer | yes | minimum=1; maximum=3 |
| `budgets.infrastructure_retries` | integer | yes | minimum=1; maximum=1 |
| `budgets.cleanup_seconds` | integer | yes | minimum=1; maximum=210 |
| `stops` | array of string | yes |  |
| `evidence` | array of string | yes |  |
| `queue` | enum integration, break-fix | no |  |
| `requirement_ids` | array of string | no | uniqueItems=True |
| `lineage` | object or null | no |  |
| `priority` | integer | no |  |
| `dependencies` | array of string | no |  |
| `task_revision` | ref #/$defs/hash | no |  |
| `contract_hash` | ref #/$defs/hash | yes |  |

## [verify.json](https://github.com/benamatic/supervisor/blob/v0.3.13/supervisor/schemas/verify.json)

Structured Codex response schema.

| Field | Type or allowed values | Required | Constraints |
| --- | --- | --- | --- |
| `verdict` | enum accept, reject | yes |  |
| `finding_ids` | array of string | yes |  |
| `rationale` | string | yes |  |
| `binding` | object | yes | additionalProperties=False |
| `binding.run_id` | string | yes |  |
| `binding.attempt_id` | string | yes |  |
| `binding.task_id` | string | yes |  |
| `binding.policy` | string | yes |  |
| `binding.contract_hash` | string | yes |  |
| `binding.source_id` | string | yes |  |
| `binding.tree_id` | string | yes |  |
| `binding.candidate_id` | string | yes |  |

### Scoped engineering output

The task-bound engineer schema includes `requirement_dispositions` with an ID,
status, files, verification requests, references and rationale. Historical
handoffs without these fields remain readable as reported claims.

## Operation budgets

The optional `operation_budgets` object accepts integer seconds for `test`, `build`, `guest` and `cleanup`. Test and cleanup budgets govern local execution. Native build and guest jobs retain their separately approved recipe limits.
