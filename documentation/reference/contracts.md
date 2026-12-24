# Configuration and contracts

## Operator profile

`tools/prepare.py` creates a profile. `agency.config_from` resolves paths relative to the profile directory and validates the trust boundaries. The example at [project.example.json](../../supervisor/config/project.example.json) contains placeholders and is disabled. Provision a real runtime and manifests before use.

| Field | Meaning |
| --- | --- |
| `mode` | `project` or `fixture`. Project mode requires the routed workflow and project test commands. |
| `enabled` | Enables execution. An example profile starts disabled. |
| `objective` | Human-readable milestone supplied to the coordinator. |
| `source_root`, `state_dir` | Separate product and supervisor state directories. |
| `tasks_file`, `requirements_file` | Operator-owned task and optional requirement definitions. Approved profiles bind these to compiled artifacts. |
| `adapter_module` | Trusted importable module implementing `snapshot` and `make_packet`. Defaults to the built-in adapter. |
| `source_excludes` | Relative tooling directories excluded from source inventory. Tracked product files cannot be excluded this way. |
| `codex` | Nonempty executable argument prefix for fresh sandboxed Codex calls. |
| `protected_codex_permissions`, `codex_read_roots` | Project mode requires protected permissions. Read roots grant access to specifically selected resources. |
| `reference_roots`, `reference_revisions` | Reference directories and optional root-to-full-Git-commit pins. |
| `toolchain_root`, `execution_worker` | Allowed toolchain parent and pinned `root`, `manifest`, `manifest_sha256` of the execution runtime. |
| `test_commands`, `validation_commands` | Arrays of argv arrays. First argument resolves within the pinned runtime. Test commands are required in project mode. |
| `protected_suite` | Operator-owned `root`, `manifest`, `sha256`, and `checks` outside source and worker paths. |
| `approved_plan` | Plan `path`, `sha256`, `compiled` directory and optional delegated approval binding. Verified against actual compiled bytes. |
| `workflow` | Project mode requires `routed`. Legacy fixture execution can use the legacy path. |
| `max_concurrent_engineers` | 1 or 2, default 1. Promotion remains serial. |
| `max_packet_bytes` | Bounds model packet size, default 16000. |
| `phase_timeout_seconds`, `check_timeout_seconds` | Execution time limits used for role and command phases. |
| `sprint_target_seconds` | Target used in sprint metrics. |
| `disposable_stage_retention` | Null or a nonnegative retention count. Evidence is retained separately. |
| `observe_unittest_baseline` | Opt in to observed existing unittest failures for supported commands. New failures or missing identities cannot pass. |
| `ownership_lock_root` | Override for the shared source-lock location. Coordinators for one source must agree. |
| `independent_qa` | Oversight policy described below. |
| `change_qa` | Full or targeted selection and reviewed dependency mappings. |
| `native_qa` | Optional installation root, project identity, builds, nodes, checks and resource limits. |
| `project_qa.read_roots` | Pinned read-only dependencies with `path`, `manifest`, `sha256`. |
| `check_artifacts` | Declares trusted transfer of outputs between check commands. See `check_artifacts.declarations`. |
| `policy_evolution` | Optional bounded policy proposal settings. The prepared default disables evolution and live activation. |

Do not place secrets in profiles or task text. Paths and manifests can reveal private infrastructure. Protect the control directory and keep credentials in the operator's established credential store.

## Plan and checks

[The example plan](../../examples/onboarding/plan.json) shows `brief`, `design`, `roadmap`, `requirements`, `tasks` and `checks`. Requirements have stable `id`, `text` and `version`. Tasks contain `id`, `summary`, relative `scope`, `evidence`, `criteria`, `requirement_ids`, `queue`, `priority` and `dependencies`. Criteria must exactly match referenced requirement text in order. Queues are `integration` and `break-fix`. Dependencies must resolve without cycles.

Each check is keyed by requirement ID. A protected Python check names `test` as `ClassName::test_method` and supplies `python` source in the restricted assertion grammar. Import `unittest` and `supervisor_blackbox.check`, call `check` with literal argv and assert the returned `exit_code` or `output` against a literal. The trusted host evaluates assertions while candidate commands run isolated. See `protected_assertions.parse` for accepted syntax. A check can instead declare a `native` ID or a `blocked` prerequisite. For earlier plans a blocked requirement needs a matching task prerequisite. In version 3 adoption plans it records an acceptance prerequisite independently of engineering.

Optional `verification` metadata has version 1, `fidelity`, `purpose`, `assertion`, `fixture`, `dependencies` and `testability`. Protected fidelities are static, component, simulation and integration with purpose `routine`. Native fidelities are user, platform and device with purpose `affected` or `acceptance`.

Native plans use `native_checks` with ID, platform, requirement IDs, paths and actions or `guest_job`. Requirements may declare `native_platforms`. `native_web_runtime` accepts static or isolated. `native_builds` and `native_apps` describe approved build and installation data. Validation is implemented in `approved_plan.render` and `native_qa/contracts.py`.

Delegated adoption preserves every supplied acceptance ID and records evidence provenance. Version 3 plans group requirements into sprints and defer detailed checks to engineering and QA. A deferred check uses the candidate's project tests and independent review. Earlier plans retain their original disposition and protected-check contracts.

## Oversight and targeted checks

`independent_qa.mode` is asynchronous by default for projects and synchronous for fixtures. Disabled is restricted to fixtures. Options and defaults are shown in `qa_oversight.policy` and `DEFAULTS`.

| Option | Default | Meaning |
| --- | --- | --- |
| `sprints` | 5 | Accepted sprint trigger interval |
| `active_seconds` | 1800 | Active engineering time trigger |
| `milestones` | true | Enable milestone triggers |
| `milestone_tasks` | [] | Task IDs used for milestones |
| `high_risk_patterns` | [] | Additional path patterns for mandatory review |
| `high_risk_file_count` | 20 | Changed-file count threshold |
| `max_attempts` | 2 | Audit attempts per target |
| `phase_seconds` | 600 | Audit phase budget |
| `max_findings` | 8 | Finding limit |
| `max_open_repairs` | 4 | Open repair limit |

`change_qa.mode` defaults to full. Targeted mode accepts `requirements` keyed by ID with relative `paths`, `depends_on`, `complete` and optional `invariant`. Complete is an operator assertion that the boundary is closed. An optional `dependency_manifest` has `path` and `sha256` and supplies additional requirements. `max_probes` defaults to 2 and accepts 0–5. `probe_commands` maps IDs to reviewed commands with requirement ID and assertion. Unknown inputs widen verification. See [execution and evidence](execution.md).

## Additional operator contracts

`check_artifacts` is an array of objects with `producer`, `consumers` and `files`. Producer and consumer names use command stems such as `validation_commands-0` and `test_commands-0`. Consumers must follow the producer. Files are canonical relative paths. Workers receive `AGENCY_ARTIFACT_INPUT` and `AGENCY_ARTIFACT_OUTPUT` directories. The coordinator hashes declared outputs and checks them before transfer.

`github_issues` supports read-only task eligibility when `adapter_module` is `github_issues`. Set `repository` to the reviewed owner/repository and `tasks` to a map of task IDs to issue `number` and `revision`. Obtain the revision with `python -B supervisor/github_issues.py OWNER/REPO NUMBER`. Provide the narrowly scoped read-only token through `SUPERVISOR_GITHUB_TOKEN` in the operator environment. The monitor cancels assignments when mapped issues change or cannot be verified.

`policy_evolution` controls optional bounded proposals and live activation. The fixed settings are history limit, context mode, phase seconds and repair limit. `policy_evolution.py` constrains proposals to the documented bounds and a separate critic. The evaluator uses deterministic scenarios. Live activation requires explicit policy and a quiescent boundary. Use `policy-status` and `policy-rollback --acknowledge` to inspect or restore the prior policy.

## State and identities

The [task contract schema](../../supervisor/schemas/task-contract.schema.json) defines version 1 task identity, baseline, scope, resources, acceptance, policy, budgets and contract hash. The coordinator constructs contracts from approved inputs. Hashes bind canonical JSON or file bytes according to the caller. File hashes and tree identity originate in `adapter.snapshot`.

The [requirements ledger](../../supervisor/schemas/requirements-ledger.schema.json) version 2 contains active definitions, hash-indexed history, verification and lifecycle. Lifecycle values are planned, open, delivered, regressed and superseded. Verification binds definition, candidate, evidence and gate. A changed definition, candidate or gate can invalidate delivered proof.

The [state schema](../../supervisor/schemas/state.schema.json) describes checkpoint, cycle, attempts, decisions, task blocks, active ownership and reconciliation flags. The [lifecycle schema](../../supervisor/schemas/lifecycle-event.schema.json) describes event identity and transitions. `governance.py` stores indexed events in `lifecycle.sqlite` and imports legacy JSONL history on initialization. The schemas describe record shapes; runtime checks in the calling modules enforce additional relationships.

## Role result schemas

Files under [schemas](../../supervisor/schemas/) define structured model responses. Their fields are listed in the [schema field reference](schema-fields.md). The coordinator validates responses and checks identities and scope before acting. These model schemas do not grant execution authority.
