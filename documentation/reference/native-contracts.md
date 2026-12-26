# Native configuration and actions

## Managed setup receipts

The existing `capabilities.json` remains the provider registry. Setup records
resource identity, smoke and negative-control evidence, restricted job and build
readiness, elapsed time and the setup input fingerprint. Desktop template receipts
bind the prepared disk to the authorized backing chain and setup recipe.
The installer checks existing evidence before another boot. A replacement
template retains the prior image and receipt for existing leases. Windows image
exports may use a standalone qcow2 disk; its copied enrollment metadata and
disk hash identify it, while live smoke verification is still required for
registration.
Failures are retained under `setup-evidence/` and referenced by
`setup-state.json` and the unavailable capability record.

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
| `guest_acceptance` | Approved requirement ID to desktop platform mapping for QA-selected observers. |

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

Build and deployment recipes select their own VM identity. The build-only VM
checks authenticated agent health and, on updated nodes, the advertised restricted
build configuration and named contract digest without requiring an application
lease. The actual build independently checks the approved command, isolated
execution, toolchain and output. An older node can leave this health detail unknown
until its real build runs.

A registered desktop action smoke has a passing and failing control. A separate
restricted interactive role probe executes through `test_job` on the selected
QA template and records a receipt. Setup stores its result as `guest_job` in
the registration; legacy registrations are measured once through the project
manager. The profile records the template/job binding and outcome in
`state/native-qa/guest-role-PLATFORM.json`. Inconclusive or absent observations
keep the role pending. The role probe uses a fixed fixture and establishes
infrastructure readiness. Candidate-specific launch, inspection, input and
behavioral receipts remain independently required.
Linux QEMU uses virtio disk and network devices. Interactive guest jobs use the
configured display environment or the node's session environment. An offline
AppImage build needs an installed runtime as well as `appimagetool`.

## Diagnostics and evidence

An approved check can provide a `diagnostic_actions` list and `diagnostic_assertions` keyed by requirement ID. QA can request a bounded sequence from that vocabulary. The coordinator validates the request and records a separate diagnostic receipt. A reproduced finding can bind a repair to the original sequence. Diagnostic evidence cannot supply final approved coverage.

The manager records attempts before build and acquisition. It checks the latest relevant attempt when verifying a receipt. A failed or incomplete attempt can invalidate an earlier pass. Lease creation, readiness, execution, reset and cleanup have separate failure boundaries. Recovery acquires the recorded ownership lock before cleaning an abandoned lease. A failed cleanup remains visible for reconciliation.

For remote Apple builds, `remote` names an authenticated endpoint, catalog name and matching build contract. The contract records command, output, toolchain version and sandbox hash, with an optional timeout. The enrolled host checks its pinned sandbox and prerequisites. See the [working native guide](../../docs/native-qa.md) for host-specific setup details.

### Infrastructure selection

The installer retains the previous verified registration and its historical
receipt while a replacement is pending or failed. The requested inputs and
failure remain in setup state. New onboarding selects only a verified
registration compatible with the requested inputs. An explicit compatible
old request may reuse the old registration while the replacement remains
pending. Existing leases retain their original VM binding. Verification
checks the immutable backing chain, template identity, and independent
positive, negative and restricted-role evidence. Windows input identities use
provider-scoped file and manifest dependencies with checkout-relative names.
Historical Windows receipts are migrated only after compatibility and evidence
checks. The imported checkpoint without a saved request is recognized by its
exact historical registration and template receipt.

Setup persists the requested probe configuration path and imported-role refresh
setting with other resource inputs. Custom probe content is fingerprinted per
platform. The Windows UI Automation script contributes only to Windows identity.
A shared registry reader filters unverified or pending registrations for new
selection. Setup operations use an installation-root lock and atomic registry
and state publication; compatible historical receipts may be reused after their
identity and evidence are verified.

## Host capacity and guest observation isolation

Managers share a per-user host capacity database. Set `SUPERVISOR_NATIVE_CAPACITY_DIR`, `SUPERVISOR_NATIVE_MAX_ACTIVE` and `SUPERVISOR_NATIVE_MAX_MEMORY_MB` consistently across processes to select an operator-owned broker and limits. Expired reservations remain charged until reconciled. Candidate archives and artifacts use bounded authenticated streaming with hash verification. Guest test archives can be reused within the same lease.

Background product guest observations require a separate unprivileged
observer account and a distinct candidate probe. Historical receipts without
the required isolation cannot establish new product acceptance. Fixed role
readiness remains separate from candidate acceptance.

Windows QEMU supports reviewed visual actions through the host QMP channel.
The host captures the owned guest display, uses Windows OCR, sends bounded
input and retains content-addressed screenshots. Assertions are recomputed
against the recorded observations. The guest cannot write host evidence.
The host needs Windows OCR and the owned QEMU control channel. Unsupported
input, ambiguous text, unavailable OCR or an incompatible provider blocks
visual acceptance. Linux interactive isolation still requires a separately
provisioned secure display and is not established by a shared X session.

Linux QEMU visual observation requires a graphical session visible on
the emulated display. The Debian 12 generic base recipe supplies Xorg,
LightDM and Xfce, with QEMU Guest Agent available during role preparation.
The managed request retains the base and tools identities for root-only
repair. The Windows/WHPX host-QMP fixture passed on this base. Other hosts
and product-specific checks require their own evidence.

## Owned interruption recovery

Console reconciliation holds the installation lock. For interrupted manual
instances it verifies the recorded QEMU name and overlay, then checks QMP
and authenticated health. A missing QMP endpoint alone never releases
capacity. Process exit must be confirmed. Unknown ownership retains the charge.

Prior isolated Linux lifecycle checks demonstrated lease cancellation and cleanup. Coordinator-driven drain and compatible historical rollback require live verification.

## Restricted build errors

The native client checks authenticated response status and content type
before reading a binary header. It also recognizes older JSON error envelopes
without a content type. Restricted build diagnostics retain the child exit
or timeout and bounded, filtered output, along with the stage and command
digest. Failed builds do not publish an artifact receipt. Successful transfers
still verify the artifact digest and candidate/recipe binding. Build attempts
and lease cleanup remain governed by the existing native evidence paths.

An empty native verification group carries no native observations. An approved
native obligation requires the mapped, verified candidate-bound receipt even
when local observations of related behavior pass. Derived local engineering
criteria and their original acceptance IDs retain distinct approved scope.

Current release-owned verification measured both Windows and Linux restricted build roles and independent candidate-bound visual acceptance. Separate build and QA leases were closed and released. A derived Windows registration from an existing sealed base passed positive and negative smoke plus restricted guest readiness. The ordinary service selected both current and historical compatible versions and rejected an unavailable selection while retaining the active compatible registration.

The current Windows scheduled-role failure fixture returned child exit 7 and bounded stderr after preparation of a derived role with matching existing enrollment. Existing registrations and backing files were preserved. A compatible historical selection and reactivation completed through the service control API; an unavailable version failed while retaining the selected registration.

Guest acceptance requires explicit approved application metadata or a matching independently verified enrolled application descriptor. The built-in enrollment fixture can use its named application only when the stored smoke deployment receipt binds the known descriptor. Other missing executable identities report a resource prerequisite before build or guest selection.

On Windows-hosted QEMU desktops, candidate readiness uses an independent host QMP/OCR observation and records the visible screen after restricted launch. The readiness receipt is diagnostic only. Independent product acceptance still requires a candidate-bound visual job or an appropriately isolated background observer. The unavailable in-guest cross-identity interactive broker remains explicitly unavailable.

A real service pause drained a live release-owned coordinator lease. The coordinator and its recorded QEMU process exited, the lease closed and shared capacity was released. The unrelated pre-existing QEMU process remained alive. Normal resume continued the same approved profile.

## Software emulation

The QEMU provider supports an explicitly selected TCG accelerator. Its use establishes software-emulated behavior only. Backend, image, host and guest identities still require verified resource binding.

A prepared guest lease is consumed once per platform. Further observations
acquire their own lease. Final review can inspect the verified Python archive
entry point and host-measured syntax structure alongside the native receipt.
These excerpts do not replace behavioral observations or cleanup verification.
## Shared native observations

A declared guest observation may satisfy a mapped native obligation only when the approved job and current verified receipt match exactly. Distinct actions, negative controls, roles or freshness requirements retain separate executions.
