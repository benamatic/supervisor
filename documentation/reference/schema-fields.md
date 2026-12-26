# Schema field reference

The source schemas define structural constraints. The coordinator and plan compiler enforce additional semantic rules. Required means required by that schema, and optional fields can still be required by a particular workflow. Paths below use `[]` for array items.

## [engineer.json](../../supervisor/schemas/engineer.json)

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

## [oversight_qa.json](../../supervisor/schemas/oversight_qa.json)

Structured Codex response schema.

| Field | Type or allowed values | Required | Constraints |
| --- | --- | --- | --- |
| `criteria` | array of object | yes |  |
| `criteria[].id` | string | yes |  |
| `criteria[].status` | enum pass, fail, blocked | yes |  |
| `criteria[].rationale` | string | yes |  |
| `criteria[].assertions` | array of string | yes |  |
| `criteria[].evidence` | array of string | yes |  |
| `status` | enum pass, concerns, blocked | yes |  |
| `context_sha256` | string | yes |  |
| `findings` | array of object | yes |  |
| `findings[].severity` | enum critical, high, medium, low, informational | yes |  |
| `findings[].summary` | string | yes |  |
| `findings[].requirement_ids` | array of string | yes |  |
| `findings[].files` | array of string | yes |  |
| `findings[].evidence` | string | yes |  |
| `findings[].reproduction` | string | yes |  |
| `findings[].remediation` | string | yes |  |
| `findings[].acceptance` | string | yes |  |
| `binding` | object | yes | additionalProperties=False |
| `binding.run_id` | string | yes |  |
| `binding.attempt_id` | string | yes |  |
| `binding.task_id` | string | yes |  |
| `binding.policy` | string | yes |  |
| `binding.contract_hash` | string | yes |  |
| `binding.source_id` | string | yes |  |
| `binding.tree_id` | string | yes |  |
| `binding.candidate_id` | string | yes |  |
| `expansions` | array of object | yes |  |
| `expansions[].id` | string | yes |  |
| `expansions[].reason` | string | yes |  |
| `probes` | array of object | yes |  |
| `probes[].requirement_id` | string | yes |  |
| `probes[].command_id` | string | yes |  |
| `probes[].field` | string | yes |  |
| `probes[].operator` | string | yes |  |
| `probes[].expected` | string | yes |  |
| `probes[].reason` | string | yes |  |
| `native_requests` | array of object | yes |  |
| `native_requests[].check_id` | string | yes |  |
| `native_requests[].requirement_id` | string | yes |  |
| `native_requests[].reason` | string | yes |  |
| `native_requests[].steps` | array of object | yes |  |
| `native_requests[].steps[].operation` | enum navigate, launch, click, type, scroll, state, windows, elements, screenshot, logs, http, health, assert, assert_contains, assert_not_equal | yes |  |
| `native_requests[].steps[].selector` | string | yes |  |
| `native_requests[].steps[].value` | string | yes |  |
| `guest_requests` | array of object | yes |  |
| `guest_requests[].check_id` | string | yes |  |
| `guest_requests[].requirement_id` | string | yes |  |
| `guest_requests[].reason` | string | yes |  |
| `guest_requests[].job` | object | yes | additionalProperties=False |
| `guest_requests[].job.files` | array of object | yes |  |
| `guest_requests[].job.files[].path` | string | yes |  |
| `guest_requests[].job.files[].content` | string | yes |  |
| `guest_requests[].job.argv` | array of string | yes |  |
| `guest_requests[].job.mode` | enum background, interactive | yes |  |
| `guest_requests[].job.timeout` | integer | yes |  |
| `guest_requests[].job.observation` | object | yes | additionalProperties=False |
| `guest_requests[].job.observation.stream` | enum stdout, stderr, exit_code | yes |  |
| `guest_requests[].job.observation.operator` | enum equal, contains, not_equal | yes |  |
| `guest_requests[].job.observation.expected` | string | yes |  |
| `guest_requests[].job.probe` | array of string | yes |  |

## [plan.json](../../supervisor/schemas/plan.json)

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

## [policy_critic.json](../../supervisor/schemas/policy_critic.json)

Structured Codex response schema.

| Field | Type or allowed values | Required | Constraints |
| --- | --- | --- | --- |
| `request_id` | string | yes |  |
| `verdict` | enum review, reject | yes |  |
| `alternative` | string | yes |  |
| `benefit` | string | yes |  |
| `risk` | string | yes |  |

## [policy_propose.json](../../supervisor/schemas/policy_propose.json)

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

## [preflight.json](../../supervisor/schemas/preflight.json)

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

## [qa.json](../../supervisor/schemas/qa.json)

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

## [repair.json](../../supervisor/schemas/repair.json)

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

## [research.json](../../supervisor/schemas/research.json)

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

## [review.json](../../supervisor/schemas/review.json)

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

## [routed_qa.json](../../supervisor/schemas/routed_qa.json)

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

## [synthesize.json](../../supervisor/schemas/synthesize.json)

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

## [verify.json](../../supervisor/schemas/verify.json)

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
