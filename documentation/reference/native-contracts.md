# Native configuration and actions

The [native example](../../examples/native-qa/commands.json) shows the shape of a commands file. Its image names and hashes are placeholders. Supply reviewed, installed resources. Keep certificates and private keys outside the product and restrict access to the control directory.

## Policy

| `native_qa` field | Use |
| --- | --- |
| `project` | Native project identifier. |
| `install_root` | Operator installation containing `capabilities.json`. |
| `max_active`, `max_memory_mb` | Lease concurrency and memory limits. Defaults are 2 and 8192. |
| `builds` | Platform to approved build recipe mapping. Every check needs a recipe. |
| `nodes` | Enrolled platform endpoints with TLS certificate paths. |
| `checks` | Approved checks, supplied from the plan when bound. |
| `required_platforms` | Requirement ID to required platform list. |

Container builds specify a digest-pinned `image`, argv `command`, relative `output` and `deployment`. Web deployment includes `kind`, `runtime_image`, `entrypoint`, `browser_image` and target service/port. Static web uses its pinned local runtime. Desktop builds may use `guest_build` with a platform, VM, named contract and optional memory limit. The remote build path uses an authenticated endpoint and reviewed build contract. The implementation in `native_qa/build.py` verifies source hashes and publishes the artifact receipt last.

## Check format

Each check has an `id`, `platform`, `requirements` and source `paths`. Supply `actions` or a desktop `guest_job`. Optional verification metadata records fidelity and purpose. Optional fixture and diagnostic declarations constrain reuse and temporary observations.

| Operation | Fields beyond `operation` |
| --- | --- |
| `launch` | `app` identifier |
| `windows`, `elements`, `screenshot`, `logs` | None, where supported |
| `click`, `state` | `selector` |
| `type` | `selector`, `text` |
| `scroll` | `selector`, `direction` of up, down, left or right |
| `assert` | `selector`, `operator` and `expected` |
| `navigate` | Application-relative `path` |
| `http` | Application-relative `path`, `method` of GET |
| `health`, `restart` | `service` identifier |

Platform operations are enumerated in `native_qa/contracts.py`. Assertions support `equal`, `contains` and `not_equal`. Plans contain 1–50 actions and require an assertion. Receipts are checked in order and assertion verdicts are recomputed from observed values.

## Guest job

Desktop guest jobs contain `files` with relative `path` and `content`, literal `argv`, `mode` of background or interactive, `timeout` of 1–300 seconds and an `observation` with `stream`, `operator` and `expected`. The stream is stdout, stderr or exit_code. An optional `probe` argv must invoke the installed candidate using `{app}`. Jobs are limited to 32 files and 1 MiB of source. The coordinator checks the job digest and authenticated receipt. A nonzero observer exit is inconclusive unless the observation explicitly tests exit code.

The guest substitutes `{job}`, `{app}` and `{python}` in argv. The observer can drive the application through the authorized guest interface. Its reviewed observation must distinguish the required behavior. A script that merely prints a success marker has no independent behavioral value. Guest jobs require the configured restricted account, protected build root and sentinel, Python, path and network probe.

## QA-selected acceptance

An operator can set `native_qa.guest_acceptance` to a map of requirement IDs
to desktop platforms, such as `{"SEARCH-001": "linux"}`. The matching build
recipe supplies `guest_build` and a deployment with `node_app`. Independent QA
selects the observer during execution. Supervisor builds the candidate in a
disposable guest, installs the artifact in a fresh guest and records the
observed output and cleanup. The receipt binds the job, artifact, candidate and
provider configuration. Final review validates that receipt again.

The build-only VM checks agent health without requiring an application lease.
Linux QEMU uses virtio disk and network devices. Interactive guest jobs use the
configured display environment or the node's session environment. An offline
AppImage build needs an installed runtime as well as `appimagetool`.

## Diagnostics and evidence

An approved check can provide a `diagnostic_actions` list and `diagnostic_assertions` keyed by requirement ID. QA can request a bounded sequence from that vocabulary. The coordinator validates the request and records a separate diagnostic receipt. A reproduced finding can bind a repair to the original sequence. Diagnostic evidence cannot supply final approved coverage.

The manager records attempts before build and acquisition. It checks the latest relevant attempt when verifying a receipt. A failed or incomplete attempt can invalidate an earlier pass. Lease creation, readiness, execution, reset and cleanup have separate failure boundaries. Recovery acquires the recorded ownership lock before cleaning an abandoned lease. A failed cleanup remains visible for reconciliation.

For remote Apple builds, `remote` names an authenticated endpoint, catalog name and matching build contract. The contract records command, output, toolchain version and sandbox hash, with an optional timeout. The enrolled host checks its pinned sandbox and prerequisites. See the [working native guide](../../docs/native-qa.md) for host-specific setup details.
