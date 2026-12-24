# Native QA

Native checks exercise an approved application through a platform provider. Supported platform identifiers in the contracts are `web`, `windows`, `linux`, `android` and `ios`. Availability depends on installed, enrolled and authorized infrastructure. A declared platform does not establish a working provider.

## Setup

Start with diagnostics from the checkout. The [working setup guide](../docs/native-qa.md) retains additional platform-specific examples.

```powershell
python -B tools/native_setup.py status --root C:/SupervisorNative
python -B tools/native_setup.py --help
```

The setup command supports `install`, `repair`, `upgrade`, `uninstall` and `enroll`. Installation and managed cleanup require `--authorize`. License acceptance and elevated host changes have separate flags. Review the platform prerequisites before authorizing changes. The coordinator reads `capabilities.json` from the selected installation. Use `--native-qa-root PATH` during onboarding to retain that selection.

For standalone static web, provide an installed Chromium executable if detection cannot find one.

```powershell
$NativeRoot = 'C:/SupervisorNative'
python -B tools/native_setup.py install --root $NativeRoot --components static_web --authorize --accept-licenses
python -B tools/onboard.py --workspace C:/Work/control --mode adopt --source C:/Work/product --objective 'Complete the roadmap' --native-qa-root $NativeRoot
```

Static web packages inventoried assets with a root index.html. Container web requires Docker and Compose, pinned images and a reviewed build recipe. Supply installed image digests with `--image` where needed. The setup smoke includes a positive interaction and a failing control before registration.

## Platform prerequisites

| Platform | Provisioning boundary |
| --- | --- |
| Static web | Installed Chromium and the managed Playwright runtime. |
| Container web | Docker engine and Compose, with pinned build and runtime images. |
| Windows or Linux desktop | Licensed clean guest disk, supported hypervisor, authenticated node and interactive desktop. Windows uses UI Automation and Linux uses AT-SPI. |
| Android | JDK 17, SDK, accelerated emulator, ADB and Appium. Allow sufficient disk and memory. |
| iOS | Authorized Apple Silicon host, Xcode, simulator runtime and enrolled node. Physical devices need separate provisioned capability. |

The desktop implementation supports `hyperv` and `qemu` backends. `vm.backend_for` selects QEMU when configured or on non-Windows hosts and otherwise Hyper-V. The selected setup path and registered template determine availability. QEMU on Linux requires KVM access. A clean guest must have the node and required interactive session configured.

Example Android installation and repair on an authorized host.

```powershell
python -B tools/native_setup.py install --root $NativeRoot --components android --android-jdk C:/Tools/jdk17 --authorize --accept-licenses
python -B tools/native_setup.py repair --root $NativeRoot --components android --authorize --accept-licenses
```

Use `enroll` to prepare a native node bundle. Transfer the bundle securely to its authorized host, then run `tools/native_companion.py install --root NODE_ROOT --authorize --accept-licenses` there. Restrict the listener with host firewall rules. Keep coordinator CA and client keys private. Review the guest isolation and network boundary on the actual host before running candidate code.

The `guest_build` recipe names a desktop platform, VM, catalog name and matching contract. The contract includes command, output, toolchain command and exact toolchain output. Guest build execution needs a separate restricted account, protected root and sentinel, Python and path settings, and a fenced network probe. The Windows account configuration also needs its password file. The node checks the isolation prerequisites before building.

Use `repair` with the same root and components after a recoverable setup failure. Installation and smoke status are recorded separately from project acceptance. Uninstall can retain external images and enrollment materials. Reconcile active leases before cleanup.

Static web uses a pinned local browser runtime. Container web uses Docker Compose and prepared images. Desktop paths use owned VMs or enrolled native nodes; QEMU and platform-specific host configuration are represented in the provider code. Android uses an emulator and ADB. Optional iOS requires an enrolled Apple host and simulator tooling. The actual supported configuration is checked by `supervisor/native_qa/setup.py` and `integration.py`.

## Approved checks

Plans attach `native_platforms` to requirements and `native_checks` to the plan. Checks name requirements, source paths and either ordered actions or a desktop guest job. Actions are validated in `contracts.py`. A guest job carries files, argv, mode, timeout and an observation. The optional probe must invoke the installed candidate. `guest_jobs.measured` recomputes the verdict from the authenticated receipt.

QA selects applicable approved checks and can propose bounded diagnostic journeys or guest observers within the reviewed contract. The coordinator verifies the candidate and configuration identities, obtains a lease, executes and retains the result. A receipt must correspond to the current candidate and check. A script exit alone cannot demonstrate an application effect unless the reviewed observation establishes it. Final acceptance requires the approved coverage.

## Ownership and recovery

```mermaid
flowchart LR
  C[Coordinator] --> B[Resolve candidate build]
  B --> L[Acquire owned lease]
  L --> E[Execute reviewed actions or guest job]
  E --> O[Measure and bind receipt]
  O --> R[Release or reset lease]
  O --> G[QA and release gate]
```

`manager.py` records attempts before acquisition and tracks lease transitions in its store. A newer failed or incomplete attempt prevents an old pass from silently satisfying the same binding. Leases have resource and time limits. Node communication uses operator-provisioned certificates. Keep private keys outside project source and logs.

When a check is unavailable, inspect provider capabilities, enrollment, build receipts and the latest attempt. Restore the specific authorized prerequisite. Once other work is quiescent, `agency.py --config PROFILE native-recover --check ID` explicitly reverifies one approved check. Uncertain boundaries require reconciliation. Never substitute a mock provider for live evidence.

For a requirement needing an independently chosen desktop observer, configure
`native_qa.guest_acceptance` in the operator command configuration. See the
[native contracts](reference/native-contracts.md#qa-selected-acceptance) for
the build and evidence requirements.

## Desktop acceptance in simplified adoption

Version 3 plans retain explicit desktop acceptance by requirement and platform.
A supplied matrix can set `live_platform` to `linux` or `windows`. Planning
also records explicitly requested desktop outcomes in `guest_acceptance`.
The prepared profile carries these obligations into the existing native QA
provider. Supply a smoke-checked installation and an approved desktop build
recipe through the operator commands configuration. Missing providers remain
acceptance prerequisites. Engineering can proceed on unrelated eligible work.

Independent QA selects or authors a bounded guest observer during execution.
For GUI requirements it launches the installed candidate, operates controls and
observes the resulting state. Supervisor validates the candidate, build,
observer receipt and cleanup before promotion. Final review receives the
validated records together and judges behavioral coverage. Supervisor attaches
the proof identities to passing judgments. A blocked judgment remains blocked.

The [universal guest QA guide](../supervisor/templates/guest-qa.md) describes
inspection, selection, measurement and recovery. Supervisor first launches the
candidate in the restricted guest and probes actual inspection and input. The
selection context contains the live report and provider notes, including the
[Linux adapter](../supervisor/templates/linux-guest-qa.md). The report records
the candidate, lease, observed controls and input result; it is readiness evidence,
not product acceptance. The same lease is retained for QA's observer.

On an observer miss, QA receives the error and fresh tree in a bounded follow-up
and selects a new action against the still-running app. Supervisor retains the
initial and recovery receipts and selection order. Linux interactive jobs share
a private home for the lease so accessibility sockets survive between jobs.
A measured product mismatch follows engineering repair; an inability to measure
remains inconclusive. The final reviewer receives direct references to verified
records, and release-check revalidates the current candidate after review.
