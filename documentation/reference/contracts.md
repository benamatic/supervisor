# Configuration and contracts

## Current v0.4.0 boundary

The operator approves a canonical v1 project contract and runs an associated v2 profile and v2 logical state. Model proposals, measured observations and the completion record each have their own schema. See [schema fields](schema-fields.md) for message families, [intake](intake.md) for review and [execution](execution.md) for admission.

### Project contract and approval

The [project contract](../../supervisor/schemas/project_contract.json) has five required fields.

| Field | Meaning |
| --- | --- |
| `schema_version` | Literal 1. |
| `project` | Name, new/existing mode, current state, reviewed root, repository/checkpoint details when applicable, intended delivery and optional assurance references. |
| `objective` | Complete approved objective. |
| `roadmap` | Earlier dependencies, stable sprint and outcome IDs, acceptance criteria with expected behavior, explicit target and checkpoint. |
| `authority` | Local execution permission, editable/excluded paths, protected opaque tracked files, external/destructive operation and target grants, optional provable budget constraints. |

Optional `context` entries are absolute pinned files with path, SHA-256, purpose and kind. Constraints, assumptions, unknowns and prerequisites record intended boundaries and their responsible owner. `project_contract.validate_contract` adds defaults, checks existing absolute root, validates canonical repository URL, enforces unique IDs/earlier dependencies, scope and criterion deferral rules. Criterion keys are canonical JSON pairs of the original criterion ID and target key. A platform-only `any` target uses target key `any`; other targets are digested. Criterion definition hashes bind the normalized expected definition and ancestry. A project cannot add outcomes or authority through an assignment.

The [approval receipt](../../supervisor/schemas/approval_receipt.json) binds project/intake/request identity, canonical contract SHA-256, exact HTML review bytes, measured source root/identity, context manifest SHA-256 and approval actor/time. `project_intake.approve` admits the exact current digest and rejects stale or changed source, context or unresolved consequential unknowns. The canonical approval inputs are operator-owned outside editable product source.

### v2 profile and resources

The [profile schema](../../supervisor/schemas/project_profile.schema.json) requires `profile_version: 2`, `project_id`, absolute `source_root` and `state_dir`, hashed references `contract` and `approval`, `enabled`, and `protected_codex_permissions: true`. Source and control must be disjoint. The contract/review/approval and current context bytes are revalidated by `sprint_runtime.profile_inputs`. Linked roots and execution runtime roots overlapping project source or control are rejected.

Optional fields include `source_exclusions`, `settings_root`, `toolchain_root`, `execution_worker`, `project_qa`, `protected_suite`, `native_qa`, `resource_bindings`, `references`, `dependency_caches`, `steering`, `recovery`, `operation_budgets` and `department_budgets`. Some resource objects have more stringent semantic validation in their owning provider and worker code than the profile's top-level structure. Do not hand-author a fabricated pin. Intake can take a separately reviewed resource profile and binds only compatible explicit runtime selections. Missing required typed Windows/Linux observations stay blocked or cannot be admitted. See [intake](intake.md), [native contracts](native-contracts.md) and [engine settings](engines.md).

`department_budgets` sets positive ceilings in seconds for Engineering (up to 7200), QA (1800) and recovery (900); the runtime default for unset departments is 600 seconds. Existing `operation_budgets` bound particular provider/build/test/cleanup deadlines. The contract's optional project budget supports active and wall-time ceilings and named token/cost/provider launch/child concurrency ceilings. Current runtime cannot enforce all named hard reservations; `sprint_state.budget_hold` returns a precise prerequisite rather than accepting an unenforceable grant. Usage observations distinguish unknown or partially observed counters.

### Assignment and state identity

[assignment_binding.json](../../supervisor/schemas/assignment_binding.json) binds project, contract digest, original sprint, operation ID, attempt number, parent assignment, department, purpose, baseline, candidate, criterion keys, authority digest and workspace root. `project_contract.assignment_header/validate_result_binding` checks exact shared message fields, including candidate manifest SHA-256 when relevant. Operation identity survives a retry; the new bounded invocation has its own assignment/attempt identity.

The [sprint state schema](../../supervisor/schemas/sprint_state.schema.json) holds generation, checkpoint manifest, original sprint dispositions, exact criterion records, one owned active claim, pending or blocked operation, processed results, optional ordering overlay and usage, and final completion reference. `sprint_state.commit` compares expected generation before atomically committing the next state. Exact duplicate result admission is idempotent; conflicting and stale results are rejected. Completed state requires all criteria passed, no pending operation, active claim, blocker or unreconciled ownership.

### Result and observation protocol

Engineering reports scoped progress and candidate/delivery metadata. The host independently captures actual stage inventory and validates artifacts. QA selects observations against exact approved criteria; host execution produces [qa_observation](../../supervisor/schemas/qa_observation.json), whose SHA-256 and embedded receipt identity bind the environment, definition, candidate, actual measured commands/assertions and underlying worker/provider references. QA results must match the current assignment and criterion-target set. Release of the real worker/provider boundary is required.

A blocked operation has diagnostics, exact identity and applicable resources. Recovery may propose bounded actions through [recovery_action_request](../../supervisor/schemas/recovery_action_request.json). Operator responses are exact identity-bound receipts. Applicable nonsecret remedies can be persisted after an independently verified retry. Historical receipts stay available but must satisfy current candidate, configuration, criterion definition and oracle checks before acceptance.

The [completion record](../../supervisor/schemas/completion.json) identifies the exact approved project, owned live candidate, all implemented outcomes, accepted criteria and actual delivery. Explicit integration and release requirements need applicable evidence. The same independent evaluator supplies CLI and browser status.

### Compatibility

A pinned compatible v0.3.x release retains its original contracts. Current v2 admission cannot resume a legacy format directly. The reviewed v0.3 conversion uses [migration_receipt.json](../../supervisor/schemas/migration_receipt.json) and requires a compatible quiescent profile, preserved original obligations/evidence, verified release and explicit ownership-transfer approval. Retain historical source/profile and receipts. Existing unverified effects remain pending. See [sprint workflow](../sprint-workflow.md).

## Historical v0.3.x reference

The material below describes the pinned v0.3.x workflow and historical evidence. Use that compatible release for legacy execution.


An approved task can include `maintenance` with `kind` set to `architecture`
and a substantive `rationale`. It uses the same task scope, dependencies,
requirements and reviewed design controls as other architectural work.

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
| `codex` | Optional executable argument prefix for fresh sandboxed Codex calls. Supply it when the executable cannot be resolved automatically. |
| `protected_codex_permissions`, `codex_read_roots` | Codex project execution requires protected permissions. Read roots grant access to specifically selected resources. |
| `reference_roots`, `reference_revisions` | Reference directories and optional root-to-full-Git-commit pins. |
| `toolchain_root`, `execution_worker` | Allowed toolchain parent and pinned `root`, `manifest`, `manifest_sha256` of the execution runtime. |
| `test_commands`, `validation_commands` | Arrays of argv arrays. First argument resolves within the pinned runtime. Test commands are required in project mode. |
| `protected_suite` | Operator-owned `root`, `manifest`, `sha256`, and `checks` outside source and worker paths. |
| `approved_plan` | Plan `path`, `sha256`, `compiled` directory and optional delegated approval binding. Verified against actual compiled bytes. |
| `workflow` | Project mode requires `routed`. Legacy fixture execution can use the legacy path. |
| `max_concurrent_engineers` | 1 or 2, default 1. Promotion remains serial. |
| `max_packet_bytes` | Bounds inline model packet size, default 16000. Oversized approved assignments retain the complete bound packet in a read-only cycle evidence file and pass its path and SHA-256 to the model. |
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

Engine and provider selections are stored separately in the revisioned operator settings described in [native execution engines](engines.md). Non-Codex routes do not require a Codex executable.

Do not place secrets in profiles or task text. Paths and manifests can reveal private infrastructure. Protect the control directory and keep credentials in the operator's established credential store.

## Plan and checks

[The example plan](../../examples/onboarding/plan.json) shows `brief`, `design`, `roadmap`, `requirements`, `tasks` and `checks`. Requirements have stable `id`, `text` and `version`. Tasks contain `id`, `summary`, relative `scope`, `evidence`, `criteria`, `requirement_ids`, `queue`, `priority` and `dependencies`. Criteria must exactly match referenced requirement text in order. Queues are `integration` and `break-fix`. Dependencies must resolve without cycles.

Each check is keyed by requirement ID. A protected Python check names `test` as `ClassName::test_method` and supplies `python` source in the restricted assertion grammar. Import `unittest` and `supervisor_blackbox.check`, call `check` with literal argv and assert the returned `exit_code` or `output` against a literal. The trusted host evaluates assertions while candidate commands run isolated. See `protected_assertions.parse` for accepted syntax. A check can instead declare a `native` ID or a `blocked` prerequisite. For earlier plans a blocked requirement needs a matching task prerequisite. In version 3 adoption plans it records an acceptance prerequisite independently of engineering. A derived engineering definition includes `derived_from`, the original acceptance IDs, and an independently testable local criterion. Compilation requires the original verification-only assignments and preserves their gates.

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

### Windows build and deployment binding

A desktop recipe may declare `guest_build` with a pinned toolchain command,
version, build command and output. The deployment and build VM must match the
verified registration. Candidate, recipe and artifact identities remain bound
to build and independent QA receipts. Infrastructure reuse does not approve
candidate behavior or release.

Project profiles may bind `command_working_directories` alongside the command
groups and additional pinned `execution_worker.toolchains` with manifests.
The worker resolves each command from those read-only roots and runs it in
the declared candidate-relative working directory. The approved edit scope
uses canonical relative paths, directory prefixes ending in `/`, or `.` for
the authorized product root. Version 3 plans retain explicit acceptance
prerequisite kinds and platform obligations.
# Python dependency preparation

An operator-owned commands file may contain `python_dependencies` with `lock`
and `sha256` for a requirements file containing exact versions and SHA256 hashes.
Supply `wheelhouse` for offline installation, or explicitly set `allow_network`
to `true` to authorize downloads. Paths resolve relative to the commands file.
The pinned runtime must include pip. Preparation installs only hashed binary wheels
without dependency resolution into a new profile directory. Include transitive
dependencies in the lock. The resulting inventory is pinned and exposed to project
checks as a read-only Python import root. The supplied runtime remains unchanged.

## Operator-bound task prerequisites

A project profile may provide `task_prerequisites` keyed by task ID. Each value is a list of bindings with `id`, `kind` (engineering, resource or acceptance), `identity` and `receipt`. The receipt is an operator-owned JSON file outside the source tree. It must contain the same ID, kind and identity and a `state` of `ready`. Receipt updates wake an idle coordinator. Changing bindings changes the gate identity. A ready prerequisite permits the assigned work and does not replace independent acceptance or revise approved requirements.

The local entry point `python tools/supervisor.py` dispatches `onboard`, `prepare` and `agency` to the existing commands. Existing command paths remain supported. A Python dependency overlay requires an explicitly authorized hash-locked wheel specification; see the preparation contract above.

Install or update a local copy with `python tools/supervisor.py install --prefix PATH`. Run `python PATH/supervisor.py onboard --help` to inspect the installed entry point. Updates verify content-addressed releases and retain earlier versions. Choose a prefix outside the checkout and product source.

## Reference paths

Reference roots and revision keys resolve relative to the profile that declares
them. The shared resolver rejects links and reparse points. Absolute legacy
references remain supported. A pinned revision must identify a listed root.

## Managed runtime and locked dependencies

`tools/provision_runtime.py --installer FILE --sha256 DIGEST --prefix NEW`
provisions an operator-approved full Windows Python installer into a new owned
prefix. The digest must be supplied from an approved source. Existing compatible
runtimes remain supported. Provisioning does not authorize an installer based
on project content.

An operator commands file can bind `npm_dependencies` with `directory`,
`package.json_sha256`, `package-lock.json_sha256`, `cache`, `cache_manifest`,
`cache_sha256`, `node` and `npm_cli`. The separate `locked_dependencies`
array supports `kind` values cargo, dotnet and gradle. Each entry has a
candidate-relative `directory`, an `inputs` map of relative paths to SHA-256,
and the pinned `cache`, `cache_manifest` and `cache_sha256`. Supply an
authorized Cargo home, NuGet package feed, or Gradle user home with its required
wrapper distribution and dependency verification inputs. The worker uses
offline or locked restore and a private cache copy. Missing inputs require
operator preparation. Live .NET, Cargo and Gradle execution remains dependent
on the corresponding pinned toolchains and verified caches.


## Engine settings

`engine_settings.py` validates the default and per-role native engine,
provider, model and reasoning selection. The settings revision is a digest of
the validated settings. Updates require the current revision. Settings are
read for new invocations and native credentials remain outside project records.
See the [dashboard API](dashboard.md) for settings and infrastructure routes.

## Restricted execution resources

The optional `project_qa.scratch_root` is an existing canonical, operator-owned
local fixed-drive directory. Use a dedicated directory outside the source,
state, credentials, runtime and pinned resources. Without it, the existing
per-cycle evidence workspace remains the default.

`project_qa.system_tools` contains objects with an absolute `path`, its
`sha256`, and optional literal `probe_args` (default `["--version"]`).
Names must be unique. Optional `project_qa.command_probes` maps a command's
first argument to literal probe arguments for a pinned toolchain executable.
The default probe for non-Python command executables is `--version`.
Host executable ACLs are left unchanged. A tool that
needs access to an owned installation can use an inventoried
`project_qa.read_roots` directory. Each entry has `path`, `manifest` and
`sha256` for the manifest. Keep inventories outside the resource directory.
The existing `execution_worker.toolchains`, `locked_dependencies` and
`npm_dependencies` contracts remain supported.

Supply these fields in the operator's `--commands-file` during preparation.
Paths in that file resolve relative to the file. For example, the following
fragment supplements the literal command arrays.

```json
{
  "project_qa": {
    "scratch_root": "C:/OwnedQA/ProjectA",
    "system_tools": [
      {
        "path": "C:/Windows/System32/WindowsPowerShell/v1.0/powershell.exe",
        "sha256": "REPLACE_WITH_REVIEWED_FILE_SHA256",
        "probe_args": ["-NoProfile", "-NonInteractive", "-Command", "exit 0"]
      }
    ]
  }
}
```

For a stopped prepared profile, use `tools/bind_execution.py --profile PROFILE
--review REVIEW.json`. The review contains `profile_sha256`, `gate`,
`plan_sha256`, `checkpoint`, `resources`, `resources_sha256` and `reason`.
The gate is `routed.gate_identity`, the checkpoint is the current source
identity, and the resource digest uses `governance.digest`. The review may
replace only execution resource fields listed in the tool. The tool acquires
ownership, checks the prior identities, validates the replacement and probes
the restricted boundary before atomically replacing the profile. Its history
retains the previous profile. Stop or reconcile active work first. Resume the
same profile with `serve --resume`. Changed gates require fresh applicable
evidence through normal reconciliation.

### Disposable generated files

The operator may declare exact candidate-relative newly generated file paths
under `project_qa.generated_outputs`, keyed by check stem (for example
`test_commands-0`). Each entry has `path` and integer `max_bytes` (0 to
1 MiB). A variable filename may instead use a canonical dedicated `directory`,
a bounded `filename_pattern` applied only to immediate basenames, `max_files`
(1?16), and `max_bytes`. The worker retains size, hash and copied evidence before deleting the
disposable file. Existing candidate inventory remains immutable. Undeclared
outputs or changed candidate content produce a separate integrity error while
retaining the command exit code. Prefer declared scratch artifact outputs for
tools that support them.

A reviewed execution binding can supply missing desktop application metadata
with `resources.native_metadata`, keyed by platform. The update must refer to
the exact current profile, plan, gate, and candidate checkpoint. The host
checks the enrolled app descriptor against the current verified smoke receipt,
matching VM, application and template. An existing descriptor cannot be
replaced through this additive operation.

External capability prerequisites name the exact resource IDs. Their current
operator-bound receipts identify the observed configuration and a hashed
host evidence file in the profile state. The coordinator rejects missing,
changed or unrelated receipts. The catalogue records these extensible
capabilities without advertising an unverified provider.

### Engineer dispositions

For assigned requirement IDs, the engineering response can record implemented,
already satisfied, partial, blocked or unknown dispositions, claimed files,
verification requests, reference IDs and rationale. The host records actual
changed files separately. Claims do not replace independent verification.

## Operation budgets

Optional operation_budgets entries select bounded test and cleanup allowances. Build and guest operations retain their existing native recipe limits. Configuration identity includes the approved values. Legacy profiles retain the existing defaults.
## Retained check evidence

A retained command row identifies its original summary and hash. Reuse also validates the original worker and the current closed dependency boundary. Generated inter-check artifacts require fresh verification unless their transfer boundary is independently validated. Historical records lacking sufficient identity cannot establish reuse.
