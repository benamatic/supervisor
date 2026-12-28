# Native configuration and actions

## Current contract boundary

Native QA is an optional observation capability of the v0.4.0 sprint workflow. It executes typed, operator-reviewed checks against the actual candidate and produces independently verified receipts. For Windows/Linux desktop criteria, the approved runtime profile must select the exact applicable resources and criterion/check mappings. [Native QA](../native-qa.md) explains the operator workflow. See [configuration and contracts](contracts.md) for the common v2 approval and assignment formats.

The controlled native-intake binding check covers both Windows and Linux mappings and missing bindings without a guest launch. Broader actual application qualification remains pending.

## Native policy

`native_qa` belongs to an operator-owned reviewed runtime profile. The intake binder reconstitutes the policy for the admitted project/contract rather than adopting an arbitrary policy from product source.

| Field | Purpose |
| --- | --- |
| `project`, `contract_sha256` | Project and approved contract identity, assigned by the intake binder. |
| `install_root` | Operator installation with registered capabilities and pinned resources. |
| `max_active`, `max_memory_mb` | Provider capacity bounds (default limits depend on the selected policy). |
| `builds` | Platform-keyed approved build and deployment recipes. |
| `nodes` | Optional enrolled endpoints, TLS references and reviewed resource settings. |
| `checks` | Reviewed native check definitions. |
| `required_platforms` | Criterion ID to required platform list. |
| `guest_acceptance` | Exact reviewed criterion ID to desktop platform mapping requiring a typed guest job. |

A desktop build recipe identifies the deployment `kind`, corresponding operator-pinned VM and approved application metadata (`deployment.config.node_app` for guest acceptance). An optional `guest_build` specifies the platform, VM, named build contract, output and pinned toolchain. Build and observation recipes can select separate roles. The provider validates resource paths, template identity, registration, named build and isolation requirements. Keep image, toolchain and enrollment keys outside editable product source and control.

The current `project_intake.runtime_pin` requires exact matching Windows/Linux criterion/platform resources in the selected runtime profile and exposes missing typed checks. `project_intake.approve` revalidates applicable persisted pins on interrupted initial admission. A criterion may be local when its target permits local observation. An explicit desktop/native target requires a compatible approved resource and actual native observation; an unbound native obligation remains open. Local CLI output or a substituted platform cannot satisfy that obligation.

## Check format

Each check has a unique `id`, `platform`, approved criterion IDs in `requirements`, candidate source patterns in `paths`, and reviewed `actions` or a desktop `guest_job`. Any optional diagnostic and fixture declarations remain constrained by the same reviewed scope.

The exact check identity used in the v2 selection catalog is `native:<check-id>`. Requirements must exactly match the selected criterion IDs for that observation. Older outcome-level guest obligation mappings require a compatible reviewed conversion. Legacy checks that cannot be translated and verified remain pending.

Desktop actions are bounded to the validated operations:

| Operation | Required fields besides `operation` |
| --- | --- |
| `launch` | `app` identifier |
| `windows`, `elements`, `screenshot`, `logs` | None |
| `click`, `state` | `selector` |
| `type` | `selector`, `text` |
| `scroll` | `selector`, `direction` |
| `assert` | `selector`, `operator`, `expected` |

Read [native_qa/contracts.py](../../supervisor/native_qa/contracts.py) for exact operation sets, field types and length bounds. A plan has 1–50 actions and requires a behavioral assertion. Expected text assertions use `equal`, `contains` or `not_equal`; the observed value and applicable predicate are independently checked.

## Typed desktop guest job

[guest_jobs.py](../../supervisor/native_qa/guest_jobs.py) validates the job and independently recomputes its receipt verdict. A job contains:

- `files`, bounded relative paths and reviewed source content (at most 32 files and 1 MiB total).
- Literal `argv` and `timeout` (1–300 seconds).
- `mode` of `background` or `interactive`.
- `observation` containing `stream`, `operator` and `expected`. Permitted streams are `stdout`, `stderr` and `exit_code` with the validated comparison.
- A reviewed isolated candidate `probe` using `{app}`, or a separately validated interactive `visual_actions` job. The host visual variant uses no job files/argv or probe and ends with an actual assertion linked to the recorded expected observation.

The provider substitutes `{job}`, `{app}` and `{python}` where applicable. Text printed by an observer by itself cannot establish installed product behavior. The observation is bound to the candidate artifact, reviewed job digest, actual isolated observer/candidate invocation and authenticated receipt. Nonzero exits are inconclusive unless the expected observation explicitly tests an exit code.

## QA-selected acceptance

Independent QA receives the exact approved target and available check catalog. It can select a typed check using its pinned catalog ID; unreviewed desktop commands or a model-created substitute job cannot be promoted into an approved check. If an explicit desktop criterion has no applicable typed binding or registration, the coordinator reports the prerequisite and retains the pending criterion.

The provider builds and deploys the exact approved stage, invokes the actual permitted observation, and returns measurement and cleanup receipts. [observation_evidence.py](../../supervisor/observation_evidence.py) validates the receipt against its original assignment, candidate, expected criterion, approved provider and observation identity. Final completion rechecks applicability. A historical claim with incompatible or missing identity cannot pass a current criterion.

## Setup and recovery records

Setup records platform/provider registration, resource identity and independent smoke/readiness in the operator-owned installation. Guest registration includes authenticated role prerequisites where required. Candidate-specific build, installation and observation receipts remain independent of infrastructure readiness. The manager preserves owned leases, reservations and cleanup records and reconciles interrupted effects. Recovery operates within approved authority and current verified readiness.

## Optional browser and other providers

The code contains static and dynamic web paths and additional platform-specific operations. The static web provider packages inventoried assets and supports bounded DOM observations and same-origin GET HTTP assertions. Dynamic web recipes can support a digest-pinned provider, bounded same-origin requests with `GET`, `POST`, `PUT` or `DELETE`, JSON object bodies, test-only basic authentication, independent `json_contains` projections, two-to-four concurrent asserted requests, restart and reset in provider-owned deployment. Actual capability and target validation decide eligibility. Broad qualification of these existing paths is deferred; local dashboard use does not depend on them. Mobile and other providers likewise remain outside the current Windows/Linux complex-product testing focus. For separately reviewed work, inspect [contracts.action](../../supervisor/native_qa/contracts.py) and provider validation before using these operations.

For previous provider experiments, recovery media and historical configuration names, see the [v0.3.13 native contract reference](https://github.com/benamatic/supervisor/blob/v0.3.13/documentation/reference/native-contracts.md).
