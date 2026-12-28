# Native QA modules

## 0.4.4

[readiness.py](../../supervisor/native_qa/readiness.py) connects installation jobs to existing providers. [browser_console.py](../../supervisor/native_qa/browser_console.py) handles owned QMP frames, input, monitoring and timed visual-test handoff. See [Infrastructure and final testing](../infrastructure-042.md).

The native QA package implements the optional infrastructure boundary behind the current v2 independent QA path. Windows/Linux application checks use only reviewed compatible resources. Provider experiments and recovery transports remain available in source or older compatible releases under their original reviewed scope. See [native QA](../native-qa.md) and [native contracts](native-contracts.md).

| Component | Responsibility |
| --- | --- |
| [integration.py](../../supervisor/native_qa/integration.py) | Validates native policy, capability and selected desktop recipes; resolves exact environment, build/deployment and provider work. |
| [contracts.py](../../supervisor/native_qa/contracts.py) | Bounded native actions, check plans, assertions, identity and recomputation. |
| [guest_jobs.py](../../supervisor/native_qa/guest_jobs.py) | Reviewed typed desktop guest jobs, independent probe/visual observation identity and receipt verification. |
| [manager.py](../../supervisor/native_qa/manager.py) and [capacity.py](../../supervisor/native_qa/capacity.py) | Owned leases, resource capacity, provider lifecycle, observation and cleanup receipts. |
| [build.py](../../supervisor/native_qa/build.py) | Candidate-bound artifact construction and build receipt reuse/validation. |
| [vm.py](../../supervisor/native_qa/vm.py) and [qemu.py](../../supervisor/native_qa/qemu.py) | Verified templates, disposable VM/build leases, QMP lifecycle and explicit stop reconciliation. |
| [remote.py](../../supervisor/native_qa/remote.py), [enrollment.py](../../supervisor/native_qa/enrollment.py), [node_server.py](../../supervisor/native_qa/node_server.py) | Authenticated node transport and operator-owned enrollment. |
| [desktop_node.py](../../supervisor/native_qa/desktop_node.py), [uia.ps1](../../supervisor/native_qa/uia.ps1), [atspi.py](../../supervisor/native_qa/atspi.py) | Actual application launch and platform-specific interactive observations. |
| [guest_build.py](../../supervisor/native_qa/guest_build.py), [guest_test.py](../../supervisor/native_qa/guest_test.py), [windows_session.py](../../supervisor/native_qa/windows_session.py) | Reviewed guest-side build and test execution with role-specific isolation. |
| [host_visual.py](../../supervisor/native_qa/host_visual.py), [host_ocr.ps1](../../supervisor/native_qa/host_ocr.ps1) | Host visual observations and screenshot-bound receipts for supported desktop environments. |
| [setup.py](../../supervisor/native_qa/setup.py), [desktop_prepare.py](../../supervisor/native_qa/desktop_prepare.py), [windows_base.py](../../supervisor/native_qa/windows_base.py) | Separately authorized provider setup, template preparation and readiness evidence. |
| [manifest.json](../../supervisor/native_qa/manifest.json), [linux-base.json](../../supervisor/native_qa/linux-base.json), [windows_image](../../supervisor/native_qa/windows_image) | Pinned setup dependencies and preserved base-image recipes. |
| [console.py](../../supervisor/native_qa/console.py), [image_activation.py](../../supervisor/native_qa/image_activation.py), [binding.py](../../supervisor/native_qa/binding.py) | Operator-owned infrastructure jobs, image selection and reviewed binding helpers. |

The v2 caller is [functional_qa.py](../../supervisor/functional_qa.py) with [observation_evidence.py](../../supervisor/observation_evidence.py). Initial resource pinning uses [project_intake.py](../../supervisor/project_intake.py); exact check selection, current binding and receipt collection use the existing [sprint_runtime.py](../../supervisor/sprint_runtime.py) boundary. Native setup has a distinct authority and is not a default project execution phase.

## Optional and historical infrastructure

| Area | Retained source |
| --- | --- |
| Static and dynamic web | [local_web.py](../../supervisor/native_qa/local_web.py), [web.py](../../supervisor/native_qa/web.py), [browser_runner.py](../../supervisor/native_qa/browser_runner.py), [Dockerfile.browser](../../supervisor/native_qa/Dockerfile.browser). Dynamic recipes include bounded same-origin writes, restart/reset and lease-owned persistent data. |
| Mobile and Mac | [mobile_node.py](../../supervisor/native_qa/mobile_node.py), [mac_build.py](../../supervisor/native_qa/mac_build.py), [appium](../../supervisor/native_qa/appium). |
| Recovery and snapshot | [recovery.py](../../supervisor/native_qa/recovery.py), [recovery_bridge.py](../../supervisor/native_qa/recovery_bridge.py), [hibernate_broker.py](../../supervisor/native_qa/hibernate_broker.py), [media.py](../../supervisor/native_qa/media.py), [pinned_media.py](../../supervisor/native_qa/pinned_media.py), [store_verifier.py](../../supervisor/native_qa/store_verifier.py), [archive_reader.py](../../supervisor/native_qa/archive_reader.py), [bounded_nbd.py](../../supervisor/native_qa/bounded_nbd.py). |

These modules do not establish support claims beyond the recorded capability evidence. The current manual-validation scope focuses on Windows/Linux application workloads. No Docker, additional platform provisioning or recovery-image work is needed to prepare the core candidate. The [historical v0.3.13 API inventory](https://github.com/benamatic/supervisor/blob/v0.3.13/documentation/reference/native-modules.md) describes earlier symbols and experiment-specific transports.
