# Native QA

## v0.3.12 development boundaries

Recovery media must be an explicitly authorized, content-addressed BIOS ISO. The logical target and stopped-source observations are bound to the candidate and owned lease. Product artifact verification, reviewed operation approval, and independent resume observations remain necessary for acceptance.


## Recovery ownership and limits

Reviewed capture uses a read-only logical target and an independently verified
archive. Recovery boot receives a private read-only key sector only for the
approved operation. The key is never attached to the system boot or stored in
the captured guest. The host verifies the archive independently before restore.
The bounded NBD transport checks approved changed ranges and enforces a durable
unique-cluster write quota for the system boot. Interrupted ownership or quota
failures require reconciliation. A quota is an upper bound, and exhaustion
fails closed. Full-disk recovery uses a geometry-bound immutable lease of at most 12 hours when the enrolled node explicitly supports it. Ordinary leases retain their one-hour limit.

The registered 64 GiB logical geometry permits up to 1,048,576 fixed-size
chunks and a 128 MiB manifest. Resource capacity and remaining lease time are
checked independently. These bounds do not establish actual product boot or
session rollback.

## Native verifier runtime

The optional archive verifier uses the separately pinned cryptography wheels in
`requirements-native.txt`. Provision a new owned Windows worker with
`tools/provision_runtime.py --installer PATH --sha256 SHA256 --prefix NEW_PATH --native`
using an operator-approved Python installer. The option installs hash-verified
wheels before sealing the full runtime inventory. Bind that inventory through
the reviewed project configuration. Never modify an already pinned runtime.
The published wheel set covers standard CPython 3.11 through 3.15 on x86-64
Windows and Linux with glibc 2.34 or newer.

## Local infrastructure console

Open Infrastructure in the unified service and select an existing managed
installation. The console accepts registered Windows and Linux desktop roles.
Manual QEMU guests use owned overlays and shared capacity reservations.
Graceful shutdown verifies process exit before releasing capacity. A retained
overlay can be restarted. An archived overlay remains on disk for inspection.
Force stop requires the exact instance ID.

Image selection verifies retained registrations before changing the selection
for future leases. Role repair runs the existing native setup against a pinned
image. The optional operator-owned `console-sources.json` lists approved
Windows managed exports by ID, with `platform`, `managed_image`, `qemu_root`,
`guest_python_zip` and `guest_python_sha256`. Imports require matching
enrollment. The browser receives source IDs only. Recipe preview and changes
cover the selected source and bounded provisioning timeout.

Operations run in owned background workers with persistent job records.
Interrupted work retains capacity until ownership and cleanup are verified.
The console can request cancellation of a lease recorded in the current
project's native state. The owning worker observes cancellation and performs
its normal cleanup. The console never force-stops an agency guest. Use the
coordinator's pause or stop control to prevent additional assignments.

Native checks exercise an approved application through a platform provider. Supported platform identifiers in the contracts are `web`, `windows`, `linux`, `android` and `ios`. Availability depends on installed, enrolled and authorized infrastructure. A declared platform does not establish a working provider.

## Setup

### Managed installation and repair

Use the existing host installer with a dedicated installation root. It prepares and
verifies infrastructure without model calls. Project compilation and acceptance remain
in the project workflow.

```text
python -B tools/native_setup.py install --components static_web,web --root INSTALL_ROOT --authorize --accept-licenses
python -B tools/native_setup.py status --root INSTALL_ROOT
python -B tools/native_setup.py repair --components static_web,web --root INSTALL_ROOT --authorize --accept-licenses
```

The installer discovers a Chromium browser or installs the Playwright-pinned
Chromium into its managed root. Container web uses the existing pinned Docker
browser image and Compose fixture. Docker installation requires the applicable host
authority. A disconnected engine is started when authorized. Android setup installs
the pinned JDK, SDK, emulator, AVD and Appium, enrolls the local node and checks
the fixture. It requires host acceleration and sufficient disk space.

For a previously registered standalone browser, root-only repair retains the
resolved browser executable. Setup verifies the current browser and runtime
hashes and both independent smoke receipts before reuse. A different explicit
browser, changed executable or incompatible receipt requires verification.
Registration compatibility derives historical fingerprints from one measured
provider input inventory and checks the selected receipt once. The current
resource inputs are observed again on later requests; role readiness retains
the same verified registration and receipt within an individual preflight or
diagnostic catalog read.

For QEMU desktop preparation, the managed installation root holds a reusable
golden image and its provider registration. Supply a licensed, shut-down,
authorized qcow2 base, its SHA-256 and the QEMU toolchain once. Windows can
acquire its pinned Python runtime automatically. The base and all backing files
are read only. The installer creates its own overlay, transfers current checked-in
setup code through QEMU Guest Agent, enrolls the companion and shuts down before
sealing. Enrollment keys are reused across image updates. Superseded image disks
and receipts are retained for existing leases. Disposable build and QA leases
clone the registered template and do not have the privileged guest-agent channel.

```text
python -B tools/native_setup.py install --components windows --root INSTALL_ROOT --qemu-root QEMU_ROOT --vm-disk BASE_QCOW2 --vm-sha256 BASE_SHA256 --guest-python-zip PYTHON_ZIP --guest-python-sha256 PYTHON_SHA256 --authorize --accept-licenses
python -B tools/native_setup.py install --components linux --root INSTALL_ROOT --qemu-root QEMU_ROOT --vm-disk BASE_QCOW2 --vm-sha256 BASE_SHA256 --guest-linux-tools TOOLS_ZIP --guest-linux-tools-sha256 TOOLS_SHA256 --authorize --accept-licenses
```

Windows requires a Python runtime ZIP with `python.exe` at its root, the standard
library and TLS support. The authorized base needs the .NET Framework C# compiler,
WPF and a working interactive desktop. Linux requires a graphical system with
LightDM, Python GTK 3 and AT-SPI, systemd, nftables and QEMU Guest Agent. Its ZIP
contains the authorized executable `appimagetool` at the archive root. Linux
network isolation is installed as a persistent guest service. Windows uses a
non-administrator account, protected credentials, outbound firewall rules and an
interactive session. Use `--enable-host-features` only to authorize enabling
WHPX on Windows. A required host restart remains an operator action.

For a fresh licensed Windows image, the installer also accepts the operator's
pinned installation ISO through `--windows-install-iso` and
`--windows-install-sha256`. This is a separate, one-time image-building step; the
ordinary project workflow selects the verified `--native-qa-root`. On unchanged
resources normal deployment clones the registered golden image. The Windows
management-channel handshake waits for the guest-side virtio frontend and accepts
only its own synchronization token, including when the guest first emits a
stale parse error. The QEMU Windows image permits the authenticated companion
inbound port only from the QEMU gateway and retains the restricted runner's
outbound block. Failed companion installation logs are kept in the protected
preparation directory.

#### Windows image lifecycle

The checked-in recipe in `supervisor/native_qa/windows_image/` defines the
Packer QEMU build. The platform manifest pins Packer, its official QEMU plugin,
virtio media and the Windows Python runtime. The installer verifies release
archives, installs the plugin from its pinned HashiCorp archive and runs
`packer init`, `validate` and `build` only for a missing base. Packer creates
the answer floppy and installs Windows. Temporary HTTPS WinRM is forwarded
on loopback during the build. The build uses a random local Administrator
password and a self-signed certificate. Packer accepts that certificate only
for this isolated connection. The provisioning script checks the agent MSI
against the manifest pin and schedules removal of temporary access followed
by shutdown. The pinned MSI is unsigned. Unpinned bootstrap imports still
require a trusted signature. VNC is disabled. Keep the installation root and
build logs private.

For authorized installation media, supply its independently verified SHA-256
and the desired Windows image index. The default index is 1. Windows Server
Desktop Experience commonly uses index 2. Check the actual media before use.

```text
python -B tools/native_setup.py install --components windows --root INSTALL_ROOT --qemu-root QEMU_ROOT --windows-install-iso WINDOWS_ISO --windows-install-sha256 SHA256 --windows-image-index INDEX --authorize --accept-licenses
```

The installer obtains pinned vendor resources when needed. Supply
`--windows-virtio-iso` or `--packer-cache` to reuse authorized local resources.
WHPX and the pinned portable QEMU binaries are required. The cold build needs
Windows installation media and sufficient space for the OS, temporary files
and role overlays. Windows licensing remains the operator's responsibility.

An existing authorized qcow2 base can be supplied with `--vm-disk` and
`--vm-sha256`. An exported managed image with matching enrollment can be
imported with `--managed-image EXPORT_ROOT`. Add `--refresh-managed-role`
to prepare current role code on an owned overlay using that enrollment.
Use a dedicated installation root. The source image and enrollment remain
unchanged. The installer verifies build and independent interactive QA before
registration. Subsequent repair with unchanged inputs reuses the receipt.
Role changes reuse the base. Base changes create a new base and dependent
template. Failed attempts retain evidence and prior registration records under
`registration-history`; repair with corrected inputs or use `--retry-failed`
for an explicitly retried transient failure. Existing leases retain their
original image binding.

For routine repair of a verified Windows installation, use the saved inputs.

```text
python -B tools/native_setup.py repair --components windows --root INSTALL_ROOT --authorize --accept-licenses
```

To change the base, supply the new authorized ISO and checksum with the intended
image index. To change the role, retain the base inputs and supply the reviewed
runtime or update the role definition. A failed replacement leaves the previous
verified registration available for its original inputs. Inspect the failure
under `setup-evidence` and the Packer attempt's logs before retrying. The saved
request is in the Windows registration. Keep the referenced resources available
for a future rebuild. See [implementation status](implementation-status.md#windows-infrastructure-as-code-2026-12-24)
for measured cold and warm timings and host limitations.

The generic base requires QEMU Guest Agent on the virtio-serial channel
`org.qemu.guest_agent.0`. The managed role is configured by
`windows_setup.ps1` and sealed through the existing desktop preparation path.
Disposable leases do not expose the privileged guest-agent channel. Linux
continues to use its supplied image and existing setup script.

For an authorized remote Apple Silicon Mac, supply `--components ios`,
`--ssh-target user@host`, `--remote-root /absolute/dedicated/path`,
`--node-host HOST`, `--node-name TLS_DNS_NAME` and `--node-bind ADDRESS`.
SSH must already authenticate with a trusted known host, and the Mac must
provide Python, Xcode and an installed simulator runtime. The installer
transfers the existing protected companion bundle and invokes the Apple
installer on that host. The listener must be reachable by the coordinator.

Setup state and capabilities record verified resources and timing. Failures
include the platform, role, operation, observed cause and evidence path under
`setup-evidence/`. Repair waits on unchanged failures. Change the missing
resource or use `--retry-failed` for an explicitly retried transient error.
Existing valid receipts are checked before another boot. Keep enrollment,
runtime and setup evidence private. An unverified restricted role prevents
registration.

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

The `guest_build` recipe names a desktop platform, VM, catalog name and matching contract. The contract includes command, output, toolchain command and exact toolchain output. Guest build execution needs a separate restricted account, protected root and sentinel, Python and path settings, and a fenced network probe. The Windows account configuration also needs its password file. The node checks the isolation prerequisites before building. Configure the
restricted execution role on the actual deployment/QA VM as well. The roles may
share a prepared template and use separate disposable leases. For an authorized
guest with existing restricted resources, pass a guest-local
`--restricted-config PATH` to `tools/native_companion.py install`. Its keys
are `build_account`, `build_sentinel`, `build_network_probe`, `build_root`,
`build_python`, `build_path`, optionally `builds` and `test_session_env`.
The Windows account includes its guest-local `password_file` reference and
an interactive restricted-account session. Linux uses the supported restricted
account and display/session configuration. Existing role configuration is
retained during companion installation. Keep the password file and enrollment
keys protected in the guest and coordinator respectively.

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

For an owned QEMU lease whose guest has already powered down, cleanup checks
both the recorded process exit and a refused control connection. A missing endpoint
alone does not release capacity. A missing process identity, mismatched lease
or overlay, or active or uncertain control endpoint after the recorded PID exited
retains the lease for reconciliation. Process exit is checked through the operating
system without launching a shell or terminating another process. The manual
console and managed QA share the same exit verification. This is cleanup
evidence only and does not establish guest hibernation or session restoration.

The manual console restarts a retained overlay through the same pinned QEMU
launch configuration as a fresh lease, including the CPU model, disk interface,
network device and firmware search path. New launch records also bind the x86
BIOS and boot ROM hashes, memory, machine type and bootstrap channel selection.
Restart rejects a changed bound configuration, mismatched backing image or an
unconfirmed previous process exit. Older retained overlays use the previously
verified registration and existing restart contract. A powered manual console
instance is an operator resource and does not produce project acceptance receipts.

### Trusted read-only recovery-stage boundary

The internal native manager has a typed, single-lease recovery lifecycle for
the supervised **read-only target** feasibility stage. The trusted caller must
bind its already reviewed plan digest and the exact deployment candidate. Its
operator-owned lease configuration `recovery` contains `version: 1`,
`operation_id`, `plan_sha256`, `media_sha256`, `repository_bytes` and
`target_access: "read_only"`. The approved ISO is staged at
`native-qa/recovery-media/<media_sha256>.iso` in the manager's state root.
The manager creates a separate standalone QCOW2 repository and external
operation journal in `recovery-data/<lease>/`. The original target overlay
and verified base remain outside that directory. The reviewed caller must
establish the authorized host VM slot before acquiring the original lease;
the recovery step additionally requires its exclusive capacity reservation and
read-only host QEMU process inventory (the original target or no QEMU process,
depending on the stage). The reservation alone does not establish host ownership.
Native QA model actions and job schemas do not expose these host operations.

The trusted operator/coordinator that has independently verified the approved
plan stages its exact JSON bytes at
`recovery-approvals/plans/<plan_sha256>.json` under the manager state root.
It also stages the explicit operation approval at `recovery-approvals/<lease>.json`.
That record binds `version`, `lease`, `project`, `platform`, `candidate`,
`artifact_sha256`, `template_sha256`, `expires`, the exact reviewed `contract`,
fixed `plan` path, `machine_sha256`, `target` path/host file identity,
`media` path/hash and `repository` path/virtual bytes. The repository's actual
file identity is subsequently bound when it is created. The internal manager
revalidates the operation approval's supplied SHA-256 and complete binding,
the plan's original hash and media identity. There are no caller-selected
host paths in this interface.

Under the owning process lock, `Manager.begin_recovery(lease, approval_sha256)`
binds the resource identities and the observed running guest. Use the internal
`Manager.recovery_step(lease, approval_sha256, step)` with the following
ordered steps once the appropriate real guest-side action has occurred:

1. `observe_system_stopped` after actual native full hibernation or a separately
   measured system power-down.
2. `boot_recovery` and `observe_recovery` to start the owned ISO, with the
   selected target and ISO read-only and the external repository writable.
3. `observe_recovery_stopped` after the recovery environment has powered down.
4. `boot_system`, `observe_system`, and `finish` to resume the original launch
   configuration and reconnect to the authenticated guest node.

The host records each boot intent before launch. Unverified state does not
trigger repeat boot dispatch. Recovery after a coordinator exit can reacquire
the original lease lock and observe an already-started exact boot. An ordinary
cleanup cannot sweep an incomplete recovery lease. Remaining lease budget,
cancelled authority, base/resource identity, approved media digest, verified
power-off and attached device identities are checked by the lifecycle. Capacity
preflight charges the repository's potential growth during read-only recovery
and the target's potential growth when it returns to normal writable boot.
The `recovery` lease status reports the current durable phase or a
reconciliation requirement.

This typed host boundary has controlled lifecycle evidence, using actual
tiny QCOW2 images and simulated VM launches/observers. It does not establish
full hibernation, bootable media behavior, a native resume, or a product
archive restoration. The record always leaves `product_verified: false`;
it is not eligible for the native acceptance receipt store. Writable target
restore, multiple checkpoint/restore cycles under the same lease, normal
application access to a repository, external independent recovery-environment
observations and reviewed product-plan dispatch require further implementation
and actual compatible Windows/Linux platform acceptance.

For a requirement needing an independently chosen desktop observer, configure
`native_qa.guest_acceptance` in the operator command configuration. See the
[native contracts](reference/native-contracts.md#qa-selected-acceptance) for
the build and evidence requirements. The [live sprint report](implementation-status.md#completed-live-sprint-2026-12-23)
records the Linux guest result and release decision.

## Desktop acceptance in simplified adoption

Version 3 plans retain explicit desktop acceptance by requirement and platform.
A supplied matrix can set `live_platform` to `linux` or `windows`. Planning
also records explicitly requested desktop outcomes in `guest_acceptance`.
The prepared profile carries these obligations into the existing native QA
provider. Supply a smoke-checked installation and an approved desktop build
recipe through the operator commands configuration. The installation can also
be selected from that commands file or `SUPERVISOR_NATIVE_QA_ROOT`. A registered
basic desktop smoke and the matching build recipe are checked separately from
restricted-job readiness. The coordinator uses the authenticated smoke fixture
to execute a bounded interactive restricted job on the actual selected template,
reusing the receipt while its resource binding remains current. A missing role
configuration leaves the original acceptance pending and other eligible work
can proceed. For a prepared delegated profile, use
`--continue-onboarding --plan-only` to measure configured guest readiness
without starting engineering. To add a missing recipe, supply the reviewed
`--commands-file` with the original project commands and native build configuration.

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
not product acceptance. The same lease is retained for QA's observer. An inconclusive receipt can have
an empty result array. Supervisor retains the diagnostic and evidence ID, closes
the lease and reports the actual missing role prerequisites.

On an observer miss, QA receives the error and fresh tree in a bounded follow-up
and selects a new action against the still-running app. Supervisor retains the
initial and recovery receipts and selection order. Linux interactive jobs share
a private home for the lease so accessibility sockets survive between jobs.
A measured product mismatch follows engineering repair; an inability to measure
remains inconclusive. The final reviewer receives direct references to verified
records, and release-check revalidates the current candidate after review.

### Restricted Windows desktop templates

The interactive user must be a restricted account, and the authenticated node
must retain its privileged service identity. Reuse the configured guest-local
credential reference, protected sentinel, pinned Python and toolchain PATH.
The QEMU Windows network includes an isolated TCP sink at `10.0.2.100:9444`.
For newly provisioned compatible Windows templates, configure this endpoint as
the restricted network probe. It has no connection to a host service or the
internet. Both the privileged positive control and the restricted background
and interactive negative controls must succeed. The node's own guest-local
address is unsuitable when Windows permits local connections under the
interactive account's firewall rule.

Use a sealed, validated template and its immutable recipe for subsequent
projects. Restricted observers should invoke pinned executables or explicit
system executable paths within the guest. Windows PowerShell, for example, may
be absent from the intentionally restricted build PATH. A smoke observation
and a project-specific independent observation retain separate receipts.

### Setup request and runtime readiness

Setup records the selected custom probe configuration and imported-image role
refresh flag for later repair. Provider fingerprints include the relevant probe
definition; changes to the Windows UI Automation script affect Windows only.
Registration selection honors pending and failed replacement requests. The
coordinator retries transient restricted-role readiness failures when otherwise
idle. For installed-candidate readiness, no editable source bundle is needed.
The desktop report records available observation and input capabilities,
including non-text interfaces, and independent QA uses the applicable measured
behavior for each criterion.


## Debian 12 graphical QEMU base

The pinned Debian 12 generic amd64 recipe uses a standard kernel, 2 vCPUs,
4096 MiB RAM and an 8 GiB sparse qcow2 disk. The seed installs QEMU Guest
Agent, Xorg, LightDM, minimal Xfce, GTK/AT-SPI and the role prerequisites.
The managed installer configures the restricted runner and separate observer,
network isolation and authenticated companion. Keep the base, backing files,
enrollment and evidence private and available for repair.

Use the image URL and SHA-512 and the PyCdlib wheel SHA-256 in
`supervisor/native_qa/linux-base.json`. Download the official dated image and
the PyCdlib 1.23.0 wheel into a dedicated workspace and verify both hashes
before use. The image checksum was checked against Debian's published list.
A separate signature verification of that list was not established.

From the checkout, create the credential-free NoCloud seed with the verified
wheel. Set the variables to your authorized local paths.

```powershell
python -B tools/build_linux_seed.py --wheel $Wheel --output $Seed
& "$QemuRoot/qemu-img.exe" create -f qcow2 -F qcow2 -b $DebianImage $Gold 8G
```

The seed is for cold OS preparation only. Boot the new disk with QEMU/WHPX
(or KVM on Linux), two CPUs, 4096 MiB, standard VGA, virtio disk and network,
the read-only seed CD and a loopback QGA virtio-serial channel. For example,
on Windows with unused loopback port numbers in `$QgaPort` and `$QmpPort`:

```powershell
& "$QemuRoot/qemu-system-x86_64.exe" -accel whpx -machine q35 -cpu host -smp 2 -m 4096 -display none -vga std -drive "file=$Gold,if=virtio,format=qcow2" -drive "file=$Seed,media=cdrom,readonly=on" -netdev user,id=net0 -device virtio-net-pci,netdev=net0 -device virtio-serial-pci -chardev "socket,id=qga,host=127.0.0.1,port=$QgaPort,server=on,wait=off" -device virtserialport,chardev=qga,name=org.qemu.guest_agent.0 -qmp "tcp:127.0.0.1:$QmpPort,server=on,wait=off"
```

This temporary outbound network permits Debian package installation. Do not
forward guest services or run candidate code during cold preparation. Wait
for the QGA frontend and a successful guest-ping. Through the guest agent,
wait for `cloud-init status --wait`, verify
`/var/lib/supervisor-packages-ready`, the Xfce session file and required
commands, and record package versions and root filesystem size. Disable
further cloud-init with `touch /etc/cloud/cloud-init.disabled`, clean the
APT cache with `apt-get clean`, and request guest-agent powerdown. Wait for
QEMU to exit before removing the seed or hashing the disk. Retain the
verified backing chain and persistent DHCP configuration. No seed credentials
are needed.

Supply the sealed disk's measured SHA-256 and an authorized ZIP containing
only the trusted x86-64 type-2 `appimagetool` executable. The fixture uses
the tool's embedded runtime for offline packaging. Supply its verified
SHA-256 as well.

```powershell
python -B tools/native_setup.py install --components linux --root $NativeRoot --qemu-root $QemuRoot --vm-disk $Gold --vm-sha256 $GoldSha256 --guest-linux-tools $ToolsZip --guest-linux-tools-sha256 $ToolsSha256 --authorize --accept-licenses
python -B tools/native_setup.py repair --components linux --root $NativeRoot --authorize --accept-licenses
```

The installer prepares and verifies an owned role overlay, then uses
restricted disposable leases without QGA or outbound package access.
Root-only repair restores the saved inputs and reuses a compatible sealed
template. Keep the referenced resources in place. Host QMP visual acceptance
requires Windows OCR and a visible Xorg framebuffer. Other host configurations
and product-specific acceptance still require their own verification.

### Guest selection

A uniquely bound approved typed guest job can be selected using fresh enrolled
environment facts. Dynamic selection uses a structured response and the host
validates requirement coverage and the job. A selection alone never proves
native behavior. Retain reviewed recovery and failed observation history.

## Shared observations

Only identical approved jobs with matching current verified evidence may share a native observation. Distinct dynamic and declared actions retain separate execution.

### Restore transport boundary

Version 2 recovery contracts bind the snapshot digest, expected complete logical
target digest and sector-aligned logical size to an explicitly reviewed
`restore_write` operation. The writable attachment is limited to the retained
owned target during the recovery boot. The ordinary version 1 capture remains
read-only. The exact operation approval binds the complete contract and lease.
Before system boot, the pinned local read-only NBD tool streams and hashes
the complete logical target while the owned machine is stopped. The journal
records the matching size, digest and snapshot identity. The lease must cover
the bounded verification budget. These transport checks do not establish a
successful product restore.

### Recovery medium provisioning

Stage a reviewed, product-owned x86 BIOS bootable ISO into the existing native
QA manager before approving a recovery operation. Run
`python -B tools/native_recovery_media.py --manager-root MANAGER --iso ISO --sha256 SHA256 --authorize`.
The command checks available space, verifies the content hash and El Torito BIOS
boot catalog, and publishes a content-addressed regular file without replacing
existing media. The recovery operation rechecks the checksum and catalog. The
catalog check establishes boot structure only. Product execution, target
identity, offline capture/restore and resume require separate actual evidence.
EFI-only media is unsupported by the current BIOS QEMU boot profile.

The trusted coordinator may call
`Manager.continue_recovery(lease_id, approval_sha256, candidate, plan_sha256)`
for a previously reviewed operation. It verifies the exact approval, candidate
and plan before advancing the durable phase journal. It returns a waiting state
while the product-owned guest is still powered on. The product controls its
own hibernation and recovery shutdown. Unknown phases or changed identities
require reconciliation. A finished transport receipt has
`product_verified=false` and cannot substitute for independent product QA.

This entry point requires an already staged reviewed plan, operation approval,
pinned bootable media, a live owned lease and sufficient resource budget. The
ordinary QA scheduler does not infer those approvals from a model request.

Version 3 capture contracts bind the expected logical size and pinned NBD tool
without predicting the runtime hibernation bytes. After the owned guest stops,
the coordinator independently reads the complete target and seals its digest
against the lease, candidate, machine, target file identity, plan and medium.
The seal is checked again before returning to system boot. This establishes
source identity only. A separate independent archive reader must establish
that the product's captured manifest and all its chunks reconstruct that exact
logical digest before a restore can be authorized. The seal alone does not
certify product capture or restoration.

The native recovery capacity gate checks standard QCOW2 top-layer allocation
with the pinned image tool. QCOW data mappings do not establish host filesystem
allocation, so the gate credits no existing host data. It reserves the complete
fully allocated image estimate and 64 MiB of additional host headroom per writable image. Unsupported
layouts, shared extents, internal snapshots, external data files and failed
checks block the operation. When recovery can write both target and repository,
their budgets are combined on the same host filesystem. This bound does not
replace independent verification of captured archive contents.

### Reviewed capture scheduling

An approved desktop native check may include a `recovery` contract with
`operation_id`, `media_build`, `nbd_sha256`, `target_logical_bytes`,
`repository_bytes` and `capture_job`. The desktop policy must use one active
lease. The media recipe builds the candidate-owned BIOS ISO. The capture job
invokes the installed candidate and must arrange product-owned hibernation
after the job returns. The product-owned recovery medium must then capture to
the isolated repository and shut down. The scheduler observes the power
transitions and retains interrupted resources for reviewed reconciliation.

The check's independent guest observer must decode and hash the complete
archive, attach `manifest.json` with its logical size and digest, and print a
final JSON line containing `complete`, `logical_bytes`, `logical_sha256` and
`snapshot_sha256`. The observer and installed candidate probe must also
measure every behavior required by the approved check. The scheduler compares
the manifest and reader results with the independently sealed stopped source.
The reviewed observer implementation is responsible for decoding the actual
product format. Its identity is bound by the approved plan and native gate.

Capture transport does not authorize a writable restore. A separate reviewed
version 2 operation must bind the verified archive manifest and logical digest
to the exact owned target and lease. Independent restored-disk identity and
volatile-session continuity observations remain necessary for product
acceptance. An interrupted trigger is never silently repeated.

### Optional encrypted archive adapter and restore

The reviewed native check may select the Supervisor-owned SQA-SNAPSHOT-1
adapter. Unknown formats fail closed. This adapter verifies actual repository
bytes with a pinned read-only NBD tool and the pinned worker runtime. It
decrypts the manifest and each compressed chunk, checks every chunk digest,
and compares the complete reconstructed logical digest to the independently
sealed stopped source. Candidate output alone cannot establish capture.

The format has a 56-byte big-endian header containing the 16-byte magic
`SQA-SNAPSHOT-1\0\0`, ciphertext manifest length, a zero reserved word and
a fresh random 32-byte salt. HKDF-SHA256 derives a 32-byte AES key from the
external 32-byte master key, with that salt and info `SQA-SNAPSHOT-1`.
AES-256-GCM uses a zero 12-byte nonce for the UTF-8 JSON manifest and AAD
consisting of the magic and salt. The manifest contains version 1,
logical_bytes, logical_sha256, chunk_bytes 65536, and ordered chunks with
compressed_bytes and sha256. Each chunk contains a zlib stream encrypted
with the 12-byte big-endian index plus one. Its AAD consists of the magic,
salt, eight-byte big-endian index and the 32-byte plaintext chunk digest.
Lengths include the GCM tag. The snapshot identity is the SHA-256 of the
encrypted manifest. The operator provisions the key outside the captured
target and maps its SHA-256 to a canonical absolute path in
`native_qa.archive_keys`. The approved check pins only the key digest.
The reviewed observer attaches the ciphertext as `manifest.enc`.

An optional restore contract supplies distinct seed, archive, mutation and
restore jobs. Independent background observations establish live session
tokens A and B. A separate operation approval binds the captured archive,
source seal, stopped target and exact bounded write plan. The owned
loopback filter allows writes only to independently identified changed
clusters. The product controls recovery shutdown. Supervisor independently
hashes the stopped restored disk before boot and requires the live token A
after actual OS resume. These checks require a compatible product-owned
recovery medium and real observed session behavior. A transport receipt or
synthetic fixture alone cannot certify product acceptance. Interrupted
operations and uncertain cleanup require reviewed reconciliation.

### Retained A/B native recovery

A check covering SNAP-12 requires a reviewed `recovery.secondary` contract.
The secondary contract supplies distinct capture and restore operation IDs
and candidate-bound capture, seed, archive, mutation and restore jobs. Its
`store` layout binds the ext4 window, repository path and capture job IDs.
The same owned machine captures A and B, restores A and then restores B.
Independent live observations must match each restored volatile token to its
original and distinguish A from B. Each stopped disk and restored disk is
independently measured.

The secondary repository is a bounded QCOW2 copy-on-write child of the
sealed primary repository. Its exact parent path, file identity and capture
proof are bound to the approval. The parent remains read-only. The product
must maintain its actual persistent incremental store on the external
repository and expose the authenticated SQA-SNAPSHOT-1 export at offset zero.
The reviewed ext4 window must start after both exports end. Supervisor checks
the independently measured export lengths against the window before reading it.
Supervisor's pinned host verifier reads both ext4 volumes over read-only NBD,
authenticates the SQLite catalog and AES-GCM object files using the external
key, and checks every reference against the independently decoded export
indexes. It verifies the parent relationship, unchanged retained ciphertext
and file extents, and the actual new object bytes. This establishes product
object reuse, not host QCOW cluster allocation reuse. The product must checkpoint
its SQLite WAL and cleanly unmount the filesystem before shutdown. The
`native_qa.store_reader` toolchain must match a pinned execution-worker
toolchain inventory. Unknown formats, changed objects and missing observations
fail closed. A COW attachment or candidate-reported counters alone cannot
establish reuse.

### Lease-bound hibernation transport

An explicitly reviewed recovery check may set `hibernate_broker: true`.
The authenticated coordinator arms one capture operation at a time on the
owned disposable desktop node. The restricted installed product receives the
descriptor path in `SQA_HIBERNATE_BROKER`. The descriptor identifies the
lease, candidate, pinned target and recovery contract, and contains one
single-use nonce. Linux uses an abstract Unix socket with peer UID validation.
Windows uses a loopback socket and a descriptor restricted to the managed
account. The product sends a newline-delimited JSON object with `action`
set to `hibernate`, the descriptor's lease, candidate and target identities,
the armed `operation_id`, its nonce, and the SHA-256 of its durable handoff.
The broker accepts only that fixed action. After the coordinator retains the
successful product trigger result, it commits the request and the broker
requests native OS hibernation. This avoids interrupting the trigger receipt.
It does not run product code with elevated privileges or accept commands.

The coordinator verifies the authenticated node receipt after an independently
observed stop and resume. A receipt alone does not prove a durable handoff or
successful hibernation. The product must persist its handoff before requesting
the transition and independently verified archive, disk and live-session
evidence remains mandatory. A standalone product may use its normal
OS-authorized hibernation path when no broker is present. New node source and
setup fingerprints require reviewed owned registration provisioning before
this capability can be used. Interrupted or expired leases fail closed.

### Pinned native media inputs

A reviewed recovery `media_build` may specify `pinned_inputs` alongside its
desktop `guest_build`. Each entry maps a canonical relative destination to
an absolute host file path and SHA-256. The coordinator validates and stages
these files under `__sqa_pinned/` in the build transport. The existing
restricted guest builder verifies the combined file inventory before executing
the approved build command. Host paths remain in the coordinator's reviewed
recipe and are not passed to the guest build command.

Pinned inputs are limited to 2,048 files and 128 MiB of uncompressed data.
The normal artifact transfer limit also applies. Candidate files cannot use
the reserved namespace. Changed, missing, conflicting or noncanonical inputs
fail closed. The product's media builder remains responsible for verifying its
own input manifest and producing the approved candidate-bound output.

### Native hibernation preparation

Owned desktop preparation enables full Windows hibernation and checks the
reported power state. Linux preparation requires a directly mounted ext4
virtio root, native suspend-to-disk support, no existing active swap and
measured free space. It creates a dedicated 2,304 MiB swapfile for the approved
2 GiB guest, binds its physical resume offset to the root UUID, and updates
the guest initramfs and GRUB configuration before sealing. Unknown layouts
fail closed. These preparation checks do not establish successful hibernation
or resume. The scoped broker action and independent product acceptance still
require their own observations on the cold registered template.
