# Command reference

All paths below are relative to the Supervisor checkout unless shown otherwise. Run `python -B SCRIPT --help` or `python -B SCRIPT SUBCOMMAND --help` for the installed checkout. Examples and flags describe the inspected source.

## Main entry points

| Command | Purpose |
| --- | --- |
| `tools/onboard.py` | Guided discovery, brief or adoption, approval and continuation |
| `tools/prepare.py demo` | Create a disposable calculator profile |
| `tools/prepare.py project` | Pin an already authored contract and protected suite |
| `tools/prepare.py migrate-profile` | Create a sibling profile with a pinned suite |
| `supervisor/agency.py --config PROFILE` | Run, inspect and control a prepared profile |
| `tools/migrate_plan.py` | Migrate a quiescent profile to an approved revision |
| `tools/native_setup.py` | Inspect and provision authorized native infrastructure |

## Agency commands

| Command | Options and behavior |
| --- | --- |
| `run`, `resume` | `--cycles N` bounds fresh cycles. Resume explicitly resumes stopped work. |
| `serve` | `--poll SECONDS` (default 15, range 1–3600), `--resume`, `--cycles N`. Polls when idle. |
| `dashboard` | `--port N` (default 8765, 0 selects an available port). |
| `status`, `inspect` | Recorded summary and current bounded packet respectively. |
| `pause`, `stop` | Request cooperative cancellation. |
| `qa-request` | Request an asynchronous audit at the next accepted checkpoint. |
| `release-check` | Read-only gate. Exit 0 indicates ready, 1 indicates not ready. |
| `policy-status` | Read the policy record. |
| `policy-rollback --acknowledge` | Restore prior policy at a quiescent boundary. |
| `native-recover --check ID` | Reverify one approved native check. Optional `--resolution` is legacy. |
| `reconcile --acknowledge` | Reconcile after inspecting uncertain effects. |

Invalid arguments produce argparse errors. Agency exceptions print `Agency blocked` and return 2. A positive cycle count is required. The default profile is the example and is disabled. See [operations](../operations.md) before reconciliation.

## Flag reference

The following entries are extracted from argument declarations. Source links show the enclosing parser and exact defaults. A repeated flag accepts multiple values when marked append.

### [tools/onboard.py](../../tools/onboard.py)

| Flag | Default and action | Description |
| --- | --- | --- |
| [`--workspace`](../../tools/onboard.py#L451) | `default=Path.cwd(), type=Path` |  |
| [`--doctor`](../../tools/onboard.py#L452) | `action='store_true'` | Check host prerequisites |
| [`--discovery-turn`](../../tools/onboard.py#L453) | `argparse default` | Record a client answer or rough idea through a read-only Codex session |
| [`--approve`](../../tools/onboard.py#L454) | `argparse default` | SHA256 of explicitly approved agency/plan.json |
| [`--prepare`](../../tools/onboard.py#L455) | `action='store_true'` | Prepare a previously compiled approved plan |
| [`--runtime`](../../tools/onboard.py#L456) | `type=Path` | Provisioned standalone Windows Python directory |
| [`--mode`](../../tools/onboard.py#L457) | `choices=('guided', 'brief', 'adopt')` |  |
| [`--source`](../../tools/onboard.py#L458) | `type=Path` | Existing product root for adoption; defaults to the current project workspace |
| [`--objective`](../../tools/onboard.py#L459) | `argparse default` | Client request or brief |
| [`--spec`](../../tools/onboard.py#L460) | `type=Path` | Complete client specification or roadmap for brief or adoption intake |
| [`--handoff`](../../tools/onboard.py#L461) | `type=Path` | Concise session handoff with project identity, progress and constraints |
| [`--reference`](../../tools/onboard.py#L462) | `default=[], action='append', type=Path` | Targeted nonsecret evidence document; repeat as needed |
| [`--acceptance-matrix`](../../tools/onboard.py#L464) | `type=Path` | JSON array of cases or requirements with IDs; require every supplied ID in the approved plan |
| [`--delegate`](../../tools/onboard.py#L466) | `action='store_true'` | Authorize local scoped planning, approval and execution |
| [`--plan-only`](../../tools/onboard.py#L467) | `action='store_true'` | Stop delegated onboarding after approved compilation, before launch |
| [`--continue-onboarding`](../../tools/onboard.py#L468) | `action='store_true'` | Continue the saved onboarding stage |
| [`--commands-file`](../../tools/onboard.py#L469) | `type=Path` | Operator-owned pinned command configuration |
| [`--native-qa-root, --native-static-root`](../../tools/onboard.py#L470) | `type=Path` | Smoke-checked native QA installation with project build templates |
| [`--clarification`](../../tools/onboard.py#L472) | `argparse default` | Add a client answer before delegated planning is approved |
| [`--cycles`](../../tools/onboard.py#L473) | `type=int` | Bound the first delegated launch for a trial; omit for continuous project execution |

### [tools/prepare.py](../../tools/prepare.py)

| Flag | Default and action | Description |
| --- | --- | --- |
| [`--workspace`](../../tools/prepare.py#L75) | `required=True, type=Path` | New operator-owned directory |
| [`--runtime`](../../tools/prepare.py#L76) | `required=True, type=Path` | Provisioned standalone toolchain directory |
| [`--codex`](../../tools/prepare.py#L77) | `default='codex'` | Authorized Codex CLI executable |
| [`--codex-read-root`](../../tools/prepare.py#L78) | `default=[], action='append', type=Path` | Additional directory the Codex sandbox may read |
| [`--source`](../../tools/prepare.py#L81) | `required=True, type=Path` |  |
| [`--source-exclude`](../../tools/prepare.py#L82) | `default=[], action='append'` |  |
| [`--tasks`](../../tools/prepare.py#L84) | `required=True, type=Path` | Complete operator-authored executable task contract |
| [`--objective`](../../tools/prepare.py#L85) | `required=True` | Objective covered by the supplied contract |
| [`--commands-file`](../../tools/prepare.py#L86) | `type=Path` | JSON with test_commands and validation_commands |
| [`--protected-suite`](../../tools/prepare.py#L87) | `required=True, type=Path` | Operator-owned test directory |
| [`--protected-checks`](../../tools/prepare.py#L88) | `required=True, type=Path` | JSON array of argv, pattern and minimum rules |
| [`--approved-plan`](../../tools/prepare.py#L89) | `type=Path` | Reviewed onboarding plan |
| [`--plan-sha256`](../../tools/prepare.py#L90) | `argparse default` | Approved plan SHA256 |
| [`--delegation-record`](../../tools/prepare.py#L91) | `type=Path` | Recorded delegated plan approval |
| [`--test-command`](../../tools/prepare.py#L92) | `default=[], action='append', type=command_array` |  |
| [`--validation-command`](../../tools/prepare.py#L93) | `default=[], action='append', type=command_array` |  |
| [`--profile`](../../tools/prepare.py#L95) | `required=True, type=Path` |  |
| [`--output`](../../tools/prepare.py#L96) | `required=True, type=Path` |  |
| [`--protected-suite`](../../tools/prepare.py#L97) | `required=True, type=Path` |  |
| [`--protected-checks`](../../tools/prepare.py#L98) | `required=True, type=Path` |  |

### [supervisor/agency.py](../../supervisor/agency.py)

| Flag | Default and action | Description |
| --- | --- | --- |
| [`--config`](../../supervisor/agency.py#L2456) | `default=BASE / 'config' / 'project.example.json', type=Path` |  |
| [`--cycles`](../../supervisor/agency.py#L2460) | `type=int` | Stop after this many bounded cycles |
| [`--poll`](../../supervisor/agency.py#L2462) | `default=15, type=float` |  |
| [`--resume`](../../supervisor/agency.py#L2463) | `action='store_true'` | Explicitly resume after a stop |
| [`--cycles`](../../supervisor/agency.py#L2464) | `type=int` | Maximum completed cycles |
| [`--port`](../../supervisor/agency.py#L2466) | `default=8765, type=int` | Local HTTP port (0 selects an available port) |
| [`--check`](../../supervisor/agency.py#L2470) | `required=True` |  |
| [`--resolution`](../../supervisor/agency.py#L2471) | `argparse default` | Optional legacy retest description |
| [`--acknowledge`](../../supervisor/agency.py#L2473) | `required=True, action='store_true'` |  |
| [`--acknowledge`](../../supervisor/agency.py#L2475) | `required=True, action='store_true'` | Confirm inspection of any interrupted promotion and external effects |

### [tools/migrate_plan.py](../../tools/migrate_plan.py)

| Flag | Default and action | Description |
| --- | --- | --- |
| [`--profile`](../../tools/migrate_plan.py#L85) | `required=True, type=Path` |  |
| [`--workspace`](../../tools/migrate_plan.py#L86) | `required=True, type=Path` |  |
| [`--approve`](../../tools/migrate_plan.py#L87) | `required=True` | Reviewed plan SHA256 |
| [`--allow-assertion-revision`](../../tools/migrate_plan.py#L88) | `action='store_true'` | Approve assertion source changes with unchanged requirements, tasks and test identities |

### [supervisor/native_qa/setup.py](../../supervisor/native_qa/setup.py)

| Flag | Default and action | Description |
| --- | --- | --- |
| [`command`](../../supervisor/native_qa/setup.py#L522) | `choices=('status', 'install', 'repair', 'upgrade', 'uninstall', 'enroll')` |  |
| [`--root`](../../supervisor/native_qa/setup.py#L523) | `default=Path.home() / '.supervisor' / 'native-qa', type=Path` |  |
| [`--components`](../../supervisor/native_qa/setup.py#L524) | `default='static_web'` | Comma-separated static_web,web,windows,linux,android,ios |
| [`--browser`](../../supervisor/native_qa/setup.py#L525) | `argparse default` | Installed Chromium executable for static_web |
| [`--android-jdk`](../../supervisor/native_qa/setup.py#L526) | `type=Path` | Installed JDK for the Android smoke fixture |
| [`--node-platform`](../../supervisor/native_qa/setup.py#L527) | `choices=('windows', 'linux', 'ios')` |  |
| [`--node-host`](../../supervisor/native_qa/setup.py#L528) | `argparse default` |  |
| [`--node-name`](../../supervisor/native_qa/setup.py#L529) | `argparse default` |  |
| [`--node-bind`](../../supervisor/native_qa/setup.py#L530) | `argparse default` |  |
| [`--node-port`](../../supervisor/native_qa/setup.py#L531) | `default=9443, type=int` |  |
| [`--qemu-root`](../../supervisor/native_qa/setup.py#L532) | `type=Path` | Portable QEMU directory containing system and image executables |
| [`--vm-disk`](../../supervisor/native_qa/setup.py#L533) | `type=Path` | Clean QCOW2 guest template |
| [`--vm-sha256`](../../supervisor/native_qa/setup.py#L534) | `argparse default` |  |
| [`--vm-switch`](../../supervisor/native_qa/setup.py#L535) | `argparse default` |  |
| [`--vm-host-address`](../../supervisor/native_qa/setup.py#L536) | `argparse default` | Dedicated internal adapter IPv4 address/prefix |
| [`--probe-config`](../../supervisor/native_qa/setup.py#L537) | `type=Path` | Operator-owned platform smoke and enrollment configuration |
| [`--image`](../../supervisor/native_qa/setup.py#L538) | `default=[], action='append'` | Pinned build/runtime image to prepare |
| [`--enable-host-features`](../../supervisor/native_qa/setup.py#L539) | `action='store_true'` | Authorize elevated desktop host setup |
| [`--authorize`](../../supervisor/native_qa/setup.py#L540) | `action='store_true'` | Authorize installation or managed cleanup |
| [`--accept-licenses`](../../supervisor/native_qa/setup.py#L541) | `action='store_true'` | Confirm you reviewed applicable licenses |

### [tools/native_node.py](../../tools/native_node.py)

| Flag | Default and action | Description |
| --- | --- | --- |
| [`--config`](../../tools/native_node.py#L17) | `required=True, type=Path` |  |
| [`--stop-file`](../../tools/native_node.py#L18) | `type=Path` | Managed node shutdown marker |

### [tools/native_companion.py](../../tools/native_companion.py)

| Flag | Default and action | Description |
| --- | --- | --- |
| [`command`](../../tools/native_companion.py#L216) | `choices=('bundle', 'install')` |  |
| [`--root`](../../tools/native_companion.py#L217) | `required=True, type=Path` |  |
| [`--platform`](../../tools/native_companion.py#L218) | `choices=('windows', 'linux', 'ios')` |  |
| [`--host`](../../tools/native_companion.py#L219) | `argparse default` |  |
| [`--name`](../../tools/native_companion.py#L220) | `argparse default` | TLS DNS name |
| [`--bind`](../../tools/native_companion.py#L221) | `argparse default` | Authorized node listener address |
| [`--port`](../../tools/native_companion.py#L222) | `default=9443, type=int` |  |
| [`--authorize`](../../tools/native_companion.py#L223) | `action='store_true'` |  |
| [`--accept-licenses`](../../tools/native_companion.py#L224) | `action='store_true'` |  |

### [tools/install_apple_node.py](../../tools/install_apple_node.py)

| Flag | Default and action | Description |
| --- | --- | --- |
| [`command`](../../tools/install_apple_node.py#L21) | `choices=('csr', 'install', 'repair', 'uninstall')` |  |
| [`--root`](../../tools/install_apple_node.py#L22) | `default=Path.home() / '.supervisor' / 'apple-node', type=Path` |  |
| [`--config`](../../tools/install_apple_node.py#L23) | `type=Path` | Operator-approved node configuration |
| [`--name`](../../tools/install_apple_node.py#L24) | `argparse default` | DNS name for certificate request |
| [`--authorize`](../../tools/install_apple_node.py#L25) | `action='store_true'` |  |
| [`--accept-licenses`](../../tools/install_apple_node.py#L26) | `action='store_true'` |  |

### [tools/deploy_demo.py](../../tools/deploy_demo.py)

| Flag | Default and action | Description |
| --- | --- | --- |
| [`--config`](../../tools/deploy_demo.py#L105) | `required=True, type=Path` |  |
| [`--destination`](../../tools/deploy_demo.py#L106) | `required=True, type=Path` |  |
| [`--acknowledge`](../../tools/deploy_demo.py#L107) | `required=True, action='store_true'` |  |

### [tools/benchmark_efficiency.py](../../tools/benchmark_efficiency.py)

| Flag | Default and action | Description |
| --- | --- | --- |
| [`--journal`](../../tools/benchmark_efficiency.py#L39) | `action='store_true'` | Measure durable filesystem appends |

### [tools/benchmark_qa.py](../../tools/benchmark_qa.py)

| Flag | Default and action | Description |
| --- | --- | --- |
| [`--fault`](../../tools/benchmark_qa.py#L128) | `action='store_true'` | Also inject a defect and a delivered-feature regression |
| [`--output`](../../tools/benchmark_qa.py#L129) | `type=Path` |  |

### [tools/native_static_smoke.py](../../tools/native_static_smoke.py)

| Flag | Default and action | Description |
| --- | --- | --- |
| [`--install-root`](../../tools/native_static_smoke.py#L16) | `required=True, type=Path` |  |
| [`--evidence-root`](../../tools/native_static_smoke.py#L17) | `required=True, type=Path` |  |

### [tools/native_web_smoke.py](../../tools/native_web_smoke.py)

| Flag | Default and action | Description |
| --- | --- | --- |
| [`--browser`](../../tools/native_web_smoke.py#L19) | `argparse default` | Optional installed Chromium executable |

### [supervisor/project_runner.py](../../supervisor/project_runner.py)

| Flag | Default and action | Description |
| --- | --- | --- |
| [`--config`](../../supervisor/project_runner.py#L469) | `required=True, type=Path` |  |
| [`--stem`](../../supervisor/project_runner.py#L471) | `argparse default` |  |
| [`--stems`](../../supervisor/project_runner.py#L472) | `argparse default` | Comma-separated bounded protected check names |
| [`--timeout`](../../supervisor/project_runner.py#L473) | `required=True, type=float` |  |

### Windows native setup

`tools/native_setup.py repair --components windows --root INSTALL_ROOT --authorize --accept-licenses`
uses the persisted verified request. Supply `--windows-install-iso`,
`--windows-install-sha256` and `--windows-image-index` for a cold build.
`--windows-virtio-iso` and `--packer-cache` select local resources.
Use `--vm-disk` with `--vm-sha256` for a supplied base, or
`--managed-image EXPORT_ROOT` for a managed export with matching enrollment.
`--refresh-managed-role` prepares a role on the imported base.
Use `--retry-failed` for an unchanged failed request after correcting a
transient prerequisite. See [native QA](../native-qa.md).

During adoption, `--editable-path RELATIVE_PATH` may be repeated to restrict
the reviewed edit scope. Directory paths end in `/`. The default is the
authorized product root. `--commands-file` remains available for explicit
command selection; ordinary supported projects may use discovered commands.
`SUPERVISOR_TOOLCHAIN_ROOTS` supplies a path-separated list of authorized local
toolchain installations for discovery and manifest pinning.

## Reviewed QA recovery

Use `python supervisor/agency.py --config PROFILE qa-recover --task ID --acknowledge` at a reconciled boundary. Inspect the saved rejection, candidate, worker evidence and task identity first. Historical omitted-local-observation failures are eligible. A failed-criterion selection is eligible only when the saved rejection, stage, QA checkpoint and observation receipts match and the review records a candidate failure for the selected task. Normal resume repeats independent QA and can route a reproduced failure to scoped repair. Generic infrastructure, scope and behavioral blocks keep their existing recovery paths. The original block and rejection remain in history.

## Unified service and distribution

Run `python -B tools/supervisor.py serve --workspace PROJECT` from a clone or extraction. The common entry point also exposes `status`, `operator-link`, `submit`, `job`, `clarify`, `approve`, `pause`, `resume`, `stop`, `release-check`, `onboard`, `prepare`, `agency` and `install`. Use `tools/install_supervisor.py --prefix INSTALLATION` for a versioned copy. A prepared profile can use `tools/bind_execution.py --profile PROFILE --review REVIEW`; an approved unprepared workspace can use `tools/onboard.py --rebind-native-resources --workspace WORKSPACE --binding-review REVIEW --commands-file COMMANDS --native-qa-root INSTALLATION`.

After inspecting the saved candidate, live readiness report and independent selection rejection, a reviewed `Independent QA did not select the required guest observations` block can use the same QA-only recovery operation. The original block and failed observation history are retained, and the native acceptance itself still requires a fresh passing receipt.

### Stage inspection and measured local readiness

`onboard --workspace CONTROL --stage-status` reads the recorded contract,
stage status, task capability graph and prior transitions. It does not dispatch
agents.

`onboard --workspace CONTROL --continue-onboarding --readiness-only` measures
restricted local resource readiness on the approved profile without dispatch.
The result distinguishes configuration from the actual worker response.

A task-specific, candidate-matched verification-only guest selection timeout
can be reopened using `agency --config PROFILE guest-timeout-recover --task ID
--rejection-sha256 HASH --acknowledge` after reviewing the exact rejection and
reconciling owned resources. This authorizes one fresh attempt under the
existing budget. Original timeout evidence remains in history.

A guest-selection timeout recovery may specify a smaller
`--selection-timeout SECONDS` within the existing approved phase limit.
Alternatively, `--observations-file PATH --observations-sha256 HASH` binds a
separately reviewed, exact host visual request for the task's original
desktop requirements. The recovery records its operator provenance and
original timeout. It verifies the visible locator against a fresh live
environment report before the trusted host executes the observation. A
reviewed selection produces no inferred model usage or engine result.
Independent candidate-bound measurement and final review are still required.

### Readiness continuation

Readiness-only continuation returns a blocked outcome when the measured local
baseline is incomplete. Inspect the stage status and evidence before retrying.

## Readiness and continuation

Standalone readiness-only commands return an unsuccessful exit when readiness is blocked. Reviewed remaining-task splits preserve the approved requirement set through the plan migration workflow.

`tools/migrate_plan.py --native-policy PATH` binds an approved native policy during reviewed plan migration. Use it with `--profile`, `--workspace` and the reviewed `--approve` fingerprint.
## Continuation

Use normal resume or serve after a safe scheduler continuation. Check the recorded owner and reason in status. A blocked or uncertain worker boundary requires the existing reconciliation procedure.
