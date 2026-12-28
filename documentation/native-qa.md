# Native QA

## Grouped final desktop testing

Use the [Windows QA execution guide](qa-execution-plan.md) for setup and evidence. The operator can stage the private Windows toolkit with the source runtime. Supervisor checks readiness and owns cleanup. QA can propose bounded scripts for up to eight compatible targets in one call. Evidence stays bound to each criterion. A failed prerequisite blocks dependent actions. An uncertain input is never automatically repeated.

## New in 0.4.2

Use [guided setup and browser console](infrastructure-042.md) to connect or create an installation. The existing provider and command details below still apply. A desktop setup check can launch disposable fixtures. Passive inventory reads never start a guest.

## Scope for v0.4.0

The ordinary local workflow needs no native VM provider when a recorded criterion can be measured with approved component or CLI observations. Native QA is used when the reviewed contract explicitly requires a platform or capability that needs actual installation, execution or visual interaction.

For this core release, the owner will manually evaluate representative Windows and Linux application workloads on existing reviewed VM resources. Web/Docker, Android, iOS, additional hosts, external deployment and broad autonomous project qualification are outside the current validation campaign. Optional provider paths remain in the code. Supervisor's own operator dashboard does not need Docker.

The source implements typed native check selection and verified candidate-bound receipts. Intake binds explicitly selected Windows/Linux recipes and checks to the approved criterion IDs and exact target platform. A focused controlled intake pin check verified both target bindings and the provider-free local path without launching a guest. Earlier neutral Windows/Linux and scoped provider evidence remains historical. Registration alone cannot establish current cross-platform product completion. See [implementation status](implementation-status.md).

## Prepare and select existing resources

The operator installation root contains the provider registry, pinned executable and image identities, setup receipts and managed role information. Keep it outside product source, protected test material and project control. Use the [native setup reference](reference/cli.md#local-installation-and-supporting-tools) to inspect the existing installation first:

```powershell
python -B tools/native_setup.py status --root NATIVE_ROOT
```

Supply a reviewed execution profile containing only the resources needed for the current scope to ordinary intake, either as `submit` or `onboard` input, or on explicit approval:

```powershell
python -B tools/supervisor.py submit --workspace CONTROL --name "My project" --objective "Implement and verify the specified Windows behavior" --location PRODUCT_ROOT --target-platform windows --runtime-profile REVIEWED_RUNTIME.json
```

An OS label expresses intent; a native observation should have the applicable target plus an explicit `native` or `desktop` capability. An ordinary local CLI can target Windows without invoking a VM.

Review the generated contract and criterion IDs before approval. In the selected profile's `native_qa` configuration, the desktop build, deployment, pinned VM/toolchain/enrollment files and typed checks must match the exact reviewed criteria. Use the [native contracts](reference/native-contracts.md) reference for the binding shape. Source and project control must not contain operator-owned resource images or credentials.

`project_intake.runtime_pin` extracts compatible selected resources and pins the exact project and contract. `project_intake.approve` rechecks applicable persisted resources when retrying an interrupted initial admission. A selected profile missing a required matching desktop recipe or typed check is rejected before dispatch. Supply the reviewed runtime profile for explicit native criteria at intake or approval. If a required capability is unbound, Independent QA cannot accept the native outcome until it is explicitly bound and observed. Preserve the required target and criterion. Later reviewed resource corrections use `tools/bind_execution.py` when appropriate to the exact stopped profile, contract, checkpoint and reviewed resources.

## Windows and Linux VM resources

Use existing ready registrations when available. Creating or repairing a template is a separate operator-authorized operation. Do not run installation merely to inspect the current release.

- Windows roles need a licensed, prepared interactive desktop, the expected pinned QEMU/toolchain and enrollment configuration, and the authorized restricted runner or observer.
- Linux roles need a compatible graphical environment with the expected accessibility tools and restricted runner or observer. AppImage jobs need their approved runtime/toolchain.
- VM host acceleration, guest architecture, backing-chain identity, disk and memory requirements must be compatible with the specific registered role. Native capabilities identify actual verified resources.

The managed provider uses disposable QEMU overlays. Operator-owned bases remain immutable across candidate leases. Build and observation roles may use distinct templates. The provider owns resource acquisition, authenticated execution, stop/reset and cleanup.

The setup tool supports selection of a pinned clean qcow2 template, or an explicitly authorized managed Windows image or installation ISO. Inspect its actual options using `python -B tools/native_setup.py --help`. On an already prepared, enrolled guest, an example authorized registration uses:

```powershell
python -B tools/native_setup.py install --root NATIVE_ROOT --components windows --qemu-root QEMU_ROOT --vm-disk CLEAN_QCOW2 --vm-sha256 SHA256 --authorize --accept-licenses
```

Use `linux` for the corresponding reviewed Linux resource. Provide the documented resource-specific preparation inputs as applicable, such as a pinned Windows Python ZIP or pinned Linux tools ZIP. Review applicable licenses and verify disk space before authorizing setup. A template registration requires actual positive and negative smoke, identity and isolation checks; unavailable readiness remains a prerequisite. The historical [desktop setup recipes](https://github.com/benamatic/supervisor/blob/v0.3.13/documentation/native-qa.md) describe separately commissioned image preparation.

## Debian 12 graphical QEMU base

The source retains a pinned Debian recipe in [linux-base.json](../supervisor/native_qa/linux-base.json) and the credential-free [seed builder](../tools/build_linux_seed.py). Use verified source image and tool hashes only for separately authorized template preparation. The detailed [historical preparation procedure](https://github.com/benamatic/supervisor/blob/v0.3.13/documentation/native-qa.md#debian-12-graphical-qemu-base) covers cold guest preparation, QEMU Guest Agent, graphical role setup and sealing. Existing approved bases can be reused when their registration and resource identity remain compatible.

## Independent observation flow

1. Engineering produces a candidate in an owned stage and returns a report with exact identity.
2. Independent QA receives the approved criterion-target set and available typed check catalog. For native criteria, selection identifies the reviewed check or exact typed guest job.
3. Trusted code validates the selection, ensures recipe and provider identity and uses the existing build and deployment pipeline to create a candidate-bound artifact.
4. The provider executes the bounded observation against the actual deployed candidate. Authenticated output, artifact identity, action sequence, assertion result, configuration and cleanup are recorded.
5. Independent receipt verification decides whether the observation is applicable. Failed observations produce a reproduction and repair disposition. Missing readiness or interrupted owned effects remain explicit blockers. Final completion revalidates required current evidence.

The normal v2 flow uses [functional_qa.py](../supervisor/functional_qa.py), [observation_evidence.py](../supervisor/observation_evidence.py), [sprint_runtime.py](../supervisor/sprint_runtime.py) and [native_qa/integration.py](../supervisor/native_qa/integration.py). The bounded [native QA contracts](reference/native-contracts.md) describe typed desktop jobs and assertions.

Recovery coordinates eligible, authorized actions with the same stopped operation and uses a verified readiness result before retrying. A native resource may be prepared only with appropriate owner authority. Record unresolved prerequisites and protect the accepted source. Use normal status, pause, resume and blocker-response commands from the [command reference](reference/cli.md).

## Earlier providers and project-specific recovery

Specific snapshot, hibernation, recovery-media and guest restoration experiments are tracked by their original milestone and history. The actual snapshot project remains separate, with its earlier Windows/Linux acceptance obligations preserved. Follow the original reviewed profile and compatible release when continuing legacy work.

Earlier web/Docker, static browser and mobile adapters remain available as source or restricted capability infrastructure. Their broader qualification is deferred. Local dashboard and ordinary local projects need no web/Docker infrastructure setup.
