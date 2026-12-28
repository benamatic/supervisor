# Onboarding and operator tools

The [common command reference](cli.md) describes the supported v0.4.0 invocation sequence. The executable owners are in [tools](../../tools). The tools operate through the trusted control and reviewed resource boundaries.

## Current entry points

| Module | Purpose |
| --- | --- |
| [tools/supervisor.py](../../tools/supervisor.py) | Common local service, intake, lifecycle, status, blocker response, migration, agency and installation dispatcher. |
| [tools/onboard.py](../../tools/onboard.py) | Direct objective, clarification, exact reviewed approval, stage-status and read-only doctor. |
| [tools/migrate_v03.py](../../tools/migrate_v03.py) | Explicit inspect, reviewed transfer, validation and limited stopped-profile rollback from a compatible v0.3.x installation. |
| [tools/install_supervisor.py](../../tools/install_supervisor.py) | Seal source inventory, install a versioned release and maintain the local launcher. |
| [tools/bind_execution.py](../../tools/bind_execution.py) | Reviewed later correction of operator-owned execution resources bound to the stopped project, current approval and checkpoint. |
| [tools/provision_runtime.py](../../tools/provision_runtime.py) | Prepare and pin a separately authorized Windows Python runtime. |
| [tools/native_setup.py](../../tools/native_setup.py) | Adapter to [native_qa/setup.py](../../supervisor/native_qa/setup.py) for inspect, authorized installation, repair, enrollment and managed resource operations. |
| [tools/native_companion.py](../../tools/native_companion.py), [tools/native_node.py](../../tools/native_node.py) | Authenticated operator-owned companion installation and node startup. |
| [tools/build_linux_seed.py](../../tools/build_linux_seed.py) | Generate a credential-free seed for separately authorized Linux template preparation. |
| [tools/native_recovery_media.py](../../tools/native_recovery_media.py) | Reviewed recovery-media preparation for the relevant separately approved native project capability. |

The [native QA guide](../native-qa.md) documents the existing Windows/Linux resource boundary. Native setup is optional and never the default requirement for the local dashboard or a simple CLI project.

## Retained utilities and older entry points

| Module | Use and scope |
| --- | --- |
| [tools/prepare.py](../../tools/prepare.py) | Former demo/project preparation entry point requires the compatible v0.3.x release. Use current universal intake to prepare v2 profiles. |
| [tools/adoption.py](../../tools/adoption.py), [tools/onboarding_plan.py](../../tools/onboarding_plan.py), [tools/product_discovery.py](../../tools/product_discovery.py) | Retained helper logic and historical planning formats. The active v2 review is owned by `supervisor/project_intake.py` and `project_contract.py`. |
| [tools/migrate_plan.py](../../tools/migrate_plan.py), [tools/preprofile_binding.py](../../tools/preprofile_binding.py) | Reviewed historical plan/preprofile operations for compatible legacy workflows. |
| [tools/native_static_smoke.py](../../tools/native_static_smoke.py), [tools/native_web_smoke.py](../../tools/native_web_smoke.py) | Optional separately commissioned provider smoke fixtures. |
| [tools/install_apple_node.py](../../tools/install_apple_node.py), [tools/deploy_demo.py](../../tools/deploy_demo.py) | Retained experimental platform and deployment helpers; separate authorization and qualification. |
| [tools/benchmark_efficiency.py](../../tools/benchmark_efficiency.py), [tools/benchmark_qa.py](../../tools/benchmark_qa.py) | Historical or separately commissioned comparisons. Broad benchmark campaigns are deferred from core manual-candidate preparation. |

The [historical v0.3.13 tool API inventory](https://github.com/benamatic/supervisor/blob/v0.3.13/documentation/reference/tools-modules.md) describes earlier helper functions. Use that compatible release for actual legacy execution and preserve prior approved profiles.
