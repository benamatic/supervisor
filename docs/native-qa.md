# Native behavioral QA

Native QA is opt-in. Existing profiles retain their protected verification and
release behavior. Native-enabled profiles require asynchronous independent QA.
Run `release-check` for the read-only release decision.

## Initialize

Run these commands from the Supervisor checkout. Choose a dedicated directory
with sufficient space and pass the same root to onboarding.

```powershell
$NativeRoot = 'PATH_TO_NATIVE_ROOT'
python -B tools/native_setup.py status --root $NativeRoot
python -B tools/native_setup.py install --root $NativeRoot --components static_web --authorize --accept-licenses
python -B tools/onboard.py --workspace PATH_TO_CONTROL --mode guided --native-qa-root $NativeRoot
```

Replace the example paths. The onboarding workspace retains the installation
choice for approval, delegated planning, adoption and continuation. Select
`brief` or `adopt` with the usual objective and source arguments when
appropriate. Native-off profiles remain compatible. Review applicable licenses
before authorizing installation. Use `repair` with the same root and selected
components after a recoverable failure. `status` reports host diagnostics and
the last registered readiness. Installation smoke is the authority for
registration. Other verified components remain usable if a selection fails.

Standalone static web detects Chrome, Edge or Chromium and accepts
`--browser PATH`. Docker is optional. Static builds package inventoried assets
with a root index.html. Build scripts, package dependencies and server
toolchains require an approved isolated build/runtime recipe. Select `web`
for Docker/Compose. Prepare pinned images with repeated
`--image repository@sha256:DIGEST`. Docker Desktop may require sign-in,
administrator access and restart. Automatic Linux Docker installation
requires root on Ubuntu 24.04 amd64.

### Android

Install an authorized JDK 17 and enable host virtualization and the supported
Android emulator hypervisor. Allow at least 10 GiB free at the installation
root and sufficient memory for the emulator. Setup downloads the pinned
SDK tools and dependencies, creates the clean AVD and signed interaction
fixture, enrolls the loopback node, and runs positive and negative smoke.
The JDK path is retained for repair.

```powershell
python -B tools/native_setup.py install --root $NativeRoot --components android --android-jdk PATH_TO_JDK --authorize --accept-licenses
python -B tools/native_setup.py repair --root $NativeRoot --components android --authorize --accept-licenses
```

The managed node starts at user login. Reboot or repair after enabling
virtualization when required. Keep the SDK and managed installation on a
volume with adequate free space.

### Desktop and optional iOS

These platforms require an authorized clean guest image or an available
Apple Silicon Mac. Enrollment generates a private CA, client credentials,
server credentials and a companion bundle. Keep the CA and client keys on
the coordinator. Transfer only the bundle over an authenticated secure channel.
Restrict the node listener to the coordinator using the host firewall and
a dedicated testing network.

```powershell
python -B tools/native_setup.py enroll --root $NativeRoot --node-platform windows --node-host 127.0.0.1 --node-name qa-guest --node-bind 0.0.0.0 --authorize --accept-licenses
```

On the authorized guest, place the bundle at a stable path and run its
`tools/native_companion.py install --root PATH_TO_DEDICATED_NODE_ROOT
--authorize --accept-licenses` with Python 3.12 or later. The Windows guest
needs .NET Framework C# compilation and an interactive login. Linux needs
GTK 3, Python AT-SPI, a working graphical session and a trusted appimagetool.
The companion generates its native fixture, configuration and login startup.
Seal the authorized clean image with the interactive session and node startup
configured. Keep it free of client data. The desktop provider uses QEMU with a disposable QCOW2 overlay. On Windows
it supports a portable QEMU installation with WHPX acceleration. On Linux it
uses KVM and requires access to /dev/kvm. Supply the QEMU directory explicitly
or set SUPERVISOR_QEMU_ROOT. No Hyper-V switch or VM is created. Configure the
clean guest's network for DHCP and the authenticated node on port 9443.
QEMU forwards that port to a loopback-only host port with restricted networking.

```powershell
$Disk = 'PATH_TO_CLEAN_QCOW2'
$Qemu = 'PATH_TO_PORTABLE_QEMU'
$Hash = (Get-FileHash -Algorithm SHA256 $Disk).Hash.ToLower()
python -B tools/native_setup.py install --root $NativeRoot --components windows --qemu-root $Qemu --vm-disk $Disk --vm-sha256 $Hash --authorize --accept-licenses
```

Use a licensed, independently prepared clean image. Setup pins the QEMU
executables and retains their location for repair. Existing product guests
and their overlays remain untouched. Select `linux` for that target.
Host and guest architectures must be compatible.

For iOS, enroll with `--node-platform ios`, the Mac's reachable host, TLS DNS
name and private bind address. Run the same companion install command on the
Mac after installing Xcode, accepting its license and installing an iOS
simulator runtime. The companion creates a clean simulator and fixture,
installs pinned Appium dependencies and configures a user LaunchAgent.
Then run coordinator `install --components ios` with the same root and
authorization flags. Physical devices require separate hardware and signing
and are outside the simulator provider.

All selected platforms must pass a real positive interaction and a deliberately
failing assertion before registration. Desktop and mobile client builds still
require an approved isolated toolchain recipe and application metadata.
The approved plan may carry `native_builds` and `native_apps` by platform, or an
operator can supply builds in the commands file. A managed node consumes the
approved application metadata and the registered clean template automatically.
The existing `--probe-config` option remains available for operator-managed nodes.

Setup writes progress and capability state atomically. Resume with `repair`.
Uninstall retains Docker, images and external enrollment material. Reconcile
active leases before uninstalling a managed Android node.

## Platform support

| Target | Host and prerequisites | Execution |
| --- | --- | --- |
| Standalone static web | Installed Chromium and managed Playwright Python | Trusted static archive build, loopback asset server and sandboxed Chromium |
| Containerized web and services | Windows Docker Desktop or Linux Docker Engine and Compose | Isolated Compose network, Playwright Chromium, HTTP observations |
| Windows desktop | QEMU/WHPX Windows host or QEMU/KVM Linux host, licensed qcow2 guest, interactive UIA session | Disposable guest with authenticated desktop node |
| Linux desktop | QEMU/WHPX or QEMU/KVM, licensed or redistributable guest image, interactive X11/AT-SPI session | Disposable guest with authenticated desktop node |
| Android | Dedicated x64 Windows/Linux node, SDK, accelerated emulator, ADB and Appium | Cloned AVD, exclusive emulator port, UiAutomator2 |
| iOS | Optional Apple Silicon Mac, Xcode, simulator runtime, Appium/XCUITest | Cloned simulator over mutual TLS |

Desktop templates require a functioning interactive session and a guest
node installed within the image. QEMU uses restricted user networking,
guest addressing and firewall rules that prevent guest access to host services.
QEMU requires access to /dev/kvm. Restrict node credentials to the coordinator
and node service accounts. Verify isolation and egress rules on each host
before enabling client workloads. An internal switch alone does not establish
host isolation.

## Approve and run a project

See [the example commands file](../examples/native-qa/commands.json). Replace
all placeholder image digests, paths, requirement IDs and actions. Pass it to
`tools/prepare.py project --commands-file PATH` or the onboarding
`--commands-file PATH` workflow. The commands file carries operator-owned
infrastructure configuration. Keep it and the Supervisor state outside the
editable project. Supply the registered browser image ID from capabilities.
Pinned build and runtime images must already be installed on the Docker host.

The approved plan may specify `native_platforms` on each requirement and
`native_checks` alongside the protected checks. Each native check names its
id, platform, requirements, source paths and ordered actions. The approved
plan supplies these checks to the profile. Plan discovery can propose them
for client review. Manual profiles can supply the same fields directly in
`native_qa`. Every required platform needs a matching approved check. Keep
the protected acceptance floor in place.

Web actions support `role:button:Cancel`, `testid:playback-status` and
Playwright selectors. Mobile selectors are accessibility IDs. Desktop selectors
use UIA automation IDs or AT-SPI IDs/names. Each journey needs an observable
assertion. The coordinator accepts bounded QA requests for applicable requirements.
An approved check may include `diagnostic_actions` and
`diagnostic_assertions` keyed by requirement ID. These extend its reviewed
interaction vocabulary and observable outcomes. A request can end with
`assert`, `assert_contains` or `assert_not_equal`. The coordinator checks
the selector, value and operator against the reviewed catalog. Without an
explicit assertion it appends the check's approved assertion. A reproduced
`native-diagnostic:<index>` finding retains the exact sequence for repair
replay. Temporary results cannot satisfy final coverage. Temporary diagnostics never satisfy
the final floor. Reproduced approved failures can enter scoped break-fix when
the check includes an operator-approved `finding` with severity, files,
summary, remediation and acceptance. Repair requires a fresh original replay.

The Docker builder runs the approved command without network access or host
mounts, using the exact inventoried candidate files. It caches the artifact
and a coordinator-owned receipt by candidate and recipe. A web runtime image
contains the built artifact at /app/candidate. Native deployments use
`deployment: {kind: "android"|"windows"|"linux"|"ios", config: {...}}`,
where config names the node's app and template and, for desktops, the VM
template and guest endpoint. The artifact must be a single APK, installer,
AppImage or simulator app ZIP as appropriate. Docker builds can cross-compile
when the approved toolchain supports the target.

For Xcode builds, a recipe can instead contain `remote` with an authenticated
Mac `endpoint`, a catalog `name` and a `contract`. The contract must match
the Mac node's `builds[name]` exactly. It contains command, output, toolchain
(exact `xcodebuild -version` output), sandbox_sha256 and optional timeout.
The node must configure `build_sandbox_profile` and `build_sentinel`.
The profile must use the unquoted token `@WORKSPACE@` for the isolated
workspace and deny network access, access to node credentials and writes
outside the workspace. The node checks the pinned profile, Xcode version and
denial of sentinel reads/writes and a local listening socket before building.
The command runs from the source directory inside sandbox-exec. Use an
approved build script to run Xcode and package the simulator .app into the
declared ZIP output. The operator must review the sandbox and test additional
isolation boundaries on the actual Mac. sandbox-exec availability and Xcode
compatibility are prerequisites.
The [sandbox example](../examples/native-qa/mac-build.sb) is an untested
starting policy. Adapt and review it for the installed Xcode and Python paths.
The private sentinel must be outside every allowed read/write location.

## Operations and troubleshooting

- The quality dashboard shows registered capabilities, current leases, required
  checks and the most recently recorded checkpoint results. The release
  command validates live source and evidence independently.
- If a platform is unavailable, inspect setup status, node TLS enrollment,
  template ownership and the smoke error. Other platforms can continue.
  Required unavailable coverage blocks release.
- If the Docker engine is unreachable, start the licensed engine and rerun
  setup. Pull pinned images during setup. QA never installs dependencies.
- Check disk space, virtualization, memory limits, guest login and accessibility
  permissions after a failed boot. Inspect quarantined resources before manual
  intervention. Recovery claims only leases whose process lock is free.
- Web checks share a compatible lease and recreate application services and
  browser contexts between journeys. Desktop and mobile checks currently use
  separate clean leases. Build, acquisition, execution, reset and cleanup
  timings are recorded with the build or lease evidence.
- Use `python -B tools/native_web_smoke.py --browser PATH_TO_CHROMIUM` with
  Playwright 1.56 installed for a bounded local browser diagnostic. Its
  results cannot authorize release. The setup smoke exercises the full Compose
  path when Docker is available.


## Onboarding and standalone smoke

The selected installation root is retained in the agency workspace. Approved
native-enabled projects default to targeted verification. Explicit
`change_qa.mode: full` in the commands file retains full verification.
Task scopes, dependencies and native check paths suggest impact. The optional
approved plan `qa_dependencies` supplies paths, dependencies and explicit
completeness. A generated path alone never closes a dependency boundary.
Delegated approval requires a separate completeness rationale for each closed
boundary. Incomplete or unknown boundaries receive fresh verification.
Final review requires the exact applicable candidate floor.

For a bounded real browser smoke, choose a new empty evidence directory.

```powershell
python -B tools/native_static_smoke.py --install-root $NativeRoot --evidence-root PATH_TO_NEW_EVIDENCE
```

The report retains receipts and evidence, including the failing control.
Browser updates require setup repair to refresh the executable identity.
The loopback server serves archive entries. Browser requests are restricted
to its origin and service workers are blocked. Browser sandbox support is
required.

## Native guest builds

An approved build recipe may use `guest_build` with `platform` set to
`windows` or `linux`, a `vm` object using the existing desktop template
contract, a catalog `name`, and a `contract` matching the guest's
`builds[name]`. The contract contains `command`, `output`,
`toolchain_command` and exact `toolchain` output, with optional `timeout`.
The disposable guest can contain Windows/Linux toolchains or the Android
SDK and Gradle for APK builds. The deployment still names the actual target
provider. Xcode uses the authenticated Mac build contract described above.

Guest build agents require a privileged service, a separate non-administrator
`build_account`, a protected `build_root`, `build_python`, `build_path`,
and a protected `build_sentinel`. Windows also requires the account's
`password_file` in the account configuration. Linux requires runuser.
Set `build_network_probe` to a reachable fenced endpoint that the build
account cannot reach. The agent checks the sentinel and network denial
before executing the approved command. Configure guest ACLs and network
fencing before enrollment. The build runs under the restricted account and
the guest is destroyed after the receipt is collected. Review isolation on
the actual guest before enabling this path.

Platform smoke specifications may provide `source` and `build` for a
trusted candidate build in place of a prebuilt `config`. Setup then verifies
the deployed artifact and a separate failing assertion. Guest templates,
interactive sessions, SDK dependencies, certificates and Apple enrollment
remain necessary for their respective platforms. Configure only selected
platforms. The setup status reports missing capabilities without blocking
standalone web.

## Evidence precedence

Native observations are bound to project, candidate, artifact, environment,
platform, test definition and ordered actions. Required attempts are recorded
before capability validation, builds, acquisition, reset or interaction. A later failure, interruption or inconclusive attempt
prevents reuse of an earlier pass for that binding. A fresh successful run
after the conflicting attempt restores eligibility. Historical carry-forward
also requires a complete unchanged dependency boundary. Final coverage and
the read-only release check independently revalidate the supplied proof.
Planned requirements never acquire environments. Mixed checks require all
their requirements to be applicable.

A failed prerequisite or interrupted attempt remains unresolved for its
binding. Ordered SQLite scope metadata survives unreadable evidence files.
A later verified pass can recover the binding. Operational failures block
coverage and do not create product findings. Cross-candidate contradictions
also block historical reuse and read-only validation of older proof.


## Repeatable execution and diagnostics

An approved native check may include the following state contract.

```json
"fixture_state": {
  "version": "cancel-v1",
  "paths": ["fixtures/cancel.json"],
  "reset": "web_context"
}
```

Paths refer to inventoried candidate inputs. Use an empty list only when the
reviewed actions and immutable artifact fully determine the fixture. Specify
setup and observable preconditions in the approved actions. External mutable
state needs an independently validated reset and observation before declaring
equivalence. Unknown state prevents historical carry-forward.

Compatible web leases use clean browser contexts. Compose also recreates the
application services and anonymous volumes. Explicit `app_data` permits
compatible mobile leases to reset application data using Android package clear
or simulator uninstall and reinstall. This does not reset device settings or
keychain state. Use `fresh` for checks that need a clean device or guest.
Desktop checks retain disposable guests. Provider readiness checks observe the
application HTTP endpoint or installed application and automation session.
The build receipt is checked against the supplied input inventory.

Evidence includes purpose, resolution when supplied, fixture identity, readiness,
reset and cleanup timing, bounded failure state and the last action. Browser
capture includes bounded console and page text when supported. Native logs and
selector state are collected when available. Cleanup failures invalidate
affected proof. Failure to collect a diagnostic is recorded explicitly.

A diagnostic success never authorizes release. A later contradictory eligible
run needs a recorded resolution, such as an original assertion replay on a
repaired candidate. Routine definitive failures are retained for scoped QA
triage. Only an explicitly ambiguous native observation can trigger one
automatic diagnostic replay. Independent corroboration and mandatory repair
replay remain separate.

Live Android, iOS, Windows and Linux validation requires enrolled compatible
nodes, templates, toolchains and target hardware. Updated node and browser
runner code must be deployed through the existing setup and enrollment process
before relying on new live hooks. Controlled provider fixtures do not establish
live platform behavior.

## Intelligent guest testing

The session supplies the actual application context and authorized provider.
The planner retains the required observable outcome and platform in the approved
contract. Independent QA inspects the candidate, discovers its build and control
interfaces, and chooses an appropriate observer. QA can write a focused guest
job when existing actions or tests cannot observe the effect. Use the approved
plan revision workflow to retain a new observer as permanent acceptance
coverage. Temporary diagnostics alone cannot complete the requirement.

Provider availability comes from the registered installation selected with
`--native-qa-root` or `SUPERVISOR_NATIVE_QA_ROOT`. An unregistered VM or missing
build recipe remains a concrete prerequisite. Other eligible work can proceed.
Use the provider's existing lease and isolation lifecycle for every guest run.

For Windows and Linux desktop checks, the independent QA reviewer can request
a bounded guest job when the native action vocabulary is insufficient. The
reviewer uses the approved requirements and project evidence to select inputs,
observations and tools. It can reuse existing tests or write scripts and
fixtures. The job runs only in the owned candidate VM through the authenticated
native node. The coordinator pins the job and candidate, evaluates the
observed output, records the execution and destroys the lease. Native UI
actions remain available for ordinary journeys.

A guest job contains `files` (relative paths and UTF-8 contents), `argv`, a
`mode` of `background` or `interactive`, a timeout up to 300 seconds, and an
`observation` with a stream, operator and expected value. The guest provides
`SQA_APP_ROOT` for the installed candidate, `SQA_JOB_ROOT` for the test files,
`SQA_SOURCE_ROOT` for the verified candidate source when supplied,
and `SQA_EVIDENCE_ROOT` for up to eight attachments of at most 1 MiB each.
Arguments can also use `{app}`, `{job}` and `{python}`. Run the reviewed
observer through `argv` and leave `probe` empty for new jobs. The observer can
drive the candidate through available guest interfaces and report the actual
observed result. The node captures the execution output and binds it to the
candidate and reviewed job. Independent QA reviews the script and fixtures
to establish that the observation distinguishes the required behavior.
Previously approved jobs with a separate probe remain supported.

The QA reviewer can request temporary guest diagnostics against an approved
native check or use `guest:windows` or `guest:linux` as the check ID for an
approved requirement with a configured platform build. Repeated failures can
enter the existing repair workflow, which
replays the pinned job against the repair. Temporary diagnostics do not satisfy
final acceptance. To retain a permanent acceptance check, include the reviewed
job in the native check through the approved plan revision process. Final
coverage requires current candidate-bound evidence and independent review.
The onboarding planner can choose a guest job for a desktop requirement when
the platform and build/deployment are provisioned. Missing resources remain
blocked until available.

### Guest prerequisites

The desktop node needs the restricted account, protected root and sentinel,
Python and PATH, and fenced network probe described under Native guest builds.
The account must have access to the installed candidate and its runtime.
Windows interactive jobs require that restricted account to be logged into
the isolated guest desktop and permit interactive scheduled tasks. Linux
interactive jobs require a configured `test_session_env` with the guest
DISPLAY and any required XAUTHORITY, D-Bus or runtime directory settings.
The privileged node must be able to launch the restricted account and
verify its isolation. Configure and verify these within the disposable guest.
Ordinary authorized test dependencies may be installed there using available
guest tools and permitted package sources. Physical devices, external services,
credentials and permissions must be provisioned explicitly when required.
An unavailable prerequisite leaves acceptance pending.

## Windows image setup and reuse

For authorized Windows media, use `tools/native_setup.py install` with
`--components windows --root INSTALL_ROOT --qemu-root QEMU_ROOT`,
`--windows-install-iso WINDOWS_ISO --windows-install-sha256 SHA256` and
`--windows-image-index INDEX --authorize --accept-licenses`.
The pinned Packer/QEMU recipe builds the generic base. Desktop preparation
configures the restricted roles and verifies the template before registration.

Supply `--vm-disk` and `--vm-sha256` for an existing base, or
`--managed-image EXPORT_ROOT` for an exported image with matching enrollment.
Use `--refresh-managed-role` to prepare a current role on an imported base.
See the [native QA lifecycle](../documentation/native-qa.md) for resource
pins, recovery and warm repair.

Root-only repair uses the persisted request. Failed replacements retain the
previous verified registration and the requested failure. New onboarding
requires a compatible verified selection. Existing leases retain their binding.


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
