# Repository file reference

## Acceptance planning and command execution

[Acceptance planning](../../supervisor/acceptance_planning.py) checks proposed observer limits and overlapping examples. [Command intents](../../supervisor/schemas/qa_command_intent.json) and [review follow-ups](../../supervisor/schemas/qa_command_challenge.json) enter the [stateless compiler](../../supervisor/qa_commands.py). The existing selection, execution and admission code still owns validation and evidence. See [execution](execution.md).

[QA Testing Lab](../qa-testing-lab.md) uses [visual QA](../../supervisor/desktop_readings.py), the [standalone runner](../../tools/qa_testing_lab.py), [viewer](../../tools/qa_lab_viewer.py), [guest fixture](../../tools/qa_lab_guest.py) and [host scorer](../../tools/qa_lab_cases.py).

The [cross-provider lab](../../tools/qa_cross_lab.py) uses [bounded input](../../tools/qa_cross_input.py), the [browser and service driver](../../tools/qa_cross_web.py), [desktop adapters](../../tools/qa_cross_native.py), [host scoring](../../tools/qa_cross_score.py) and [offline replay](../../tools/qa_cross_replay.py). The [web](../../tools/qa_cross.html), [GTK](../../tools/qa_cross_gtk.py) and [WinForms](../../tools/qa_cross_guest.cs) fixtures expose public tasks and synthetic events. [Focused controls](../../tools/test_qa_cross.py) run without live providers.

[Codex model discovery](../../supervisor/codex_catalog.py) reads the signed-in CLI catalog for the [Engine controls](dashboard.md).

The following source links describe the development checkout. The installed ZIP excludes the test harnesses and optional kit builder.

[Desktop batches](../../supervisor/qa_batch.py) own compatible case planning and checkpoint reporting. [The response contract](../../supervisor/schemas/qa_batch.json) binds case programs. [The offline builder](https://github.com/benamatic/supervisor/blob/v0.4.7/tools/pack_windows_qa.py) packages [Windows tools](https://github.com/benamatic/supervisor/tree/v0.4.7/tools/windows_qa/) for [the source launcher](../../supervisor/native_qa/windows_source.py). [QA lab](https://github.com/benamatic/supervisor/blob/v0.4.7/tools/qa_lab.py) runs the disposable demonstration. The [PowerShell wrapper](https://github.com/benamatic/supervisor/blob/v0.4.7/tools/qa_windows_batch.ps1) verifies the toolkit pin and restores the calling environment. [Audio preparation](https://github.com/benamatic/supervisor/blob/v0.4.7/tools/qa_prepare_hardware.py) owns the private test image. [The repair trial](https://github.com/benamatic/supervisor/blob/v0.4.7/tools/qa_repair_lab.py) runs final QA and checks repair routing. [The index generator](https://github.com/benamatic/supervisor/blob/v0.4.7/tools/qa_trial_index.py) summarizes diagnostic and scored trials. See [Windows QA execution](../qa-execution-plan.md).

## 0.4.4

[Windows verification](../../supervisor/native_qa/windows_checks.py) groups the [managed Windows QEMU checks](../infrastructure-042.md#windows-qemu-verification) and verifies separate receipts.

[Windows base management](../../supervisor/native_qa/windows_base.py) matches and publishes QCOW2 images. [WIM restoration](../../supervisor/native_qa/windows_wim.py) owns the isolated QEMU boots, [answer media](../../supervisor/native_qa/windows_image/media.py), clock verification and image checks described in [building a Windows base](../infrastructure-042.md#building-a-windows-base).

[Windows disk import](../../supervisor/native_qa/windows_disk.py) checks and converts [prepared Windows disks](../infrastructure-042.md#prepared-windows-disks) for QEMU enrollment.

[Desktop tools](../../supervisor/desktop_tools.py) owns the capability catalogue, guest sessions, constrained input and compilation of replay actions. [Final QA](../../supervisor/final_qa.py) validates approved account selection and routes planning, fallback and replay. [Native selection](../../supervisor/native_selection.py) locates the checkout-specific Windows profile enrollment and shares the account wording rules with QA planning. [Assisted QA](../../supervisor/assisted_qa.py) requests read-only diagnosis and a bounded script correction from the configured recovery model. See [qualification](../implementation-status.md). The optional adapters are `native_qa/flaui_stage.py`, `native_qa/flaui_probe.py`, `native_qa/provider_fixture.py`, `native_qa/provider_fixture_worker.py`, `native_qa/storage_observer.py` and `tools/qa_disk_reader.py`.

[Workspace catalog](../../supervisor/workspaces.py) resolves control anchors and opens a selected project. [Infrastructure](../../supervisor/infrastructure.py) discovers managed registrations and connects shared storage. [Tool locations](../../supervisor/native_qa/locations.py) resolves QEMU and Docker. [Location picker](../../supervisor/location_picker.py) handles the optional local browse dialog.

## 0.4.4

[sandbox_setup.py](../../supervisor/native_qa/sandbox_setup.py) owns verification and the Windows preference. [sandbox.py](../../supervisor/native_qa/sandbox.py) manages disposable project desktops and guest input. [hidden_desktop.py](../../supervisor/native_qa/hidden_desktop.py) and [sandbox_hidden.ps1](../../supervisor/native_qa/sandbox_hidden.ps1) own the private client, guest preview and request transport for [Windows desktop testing](../infrastructure-042.md#windows-testing).

[sandbox_qa.py](../../supervisor/sandbox_qa.py) manages the [Sandbox lab](../qa-toolset-status.md#windows-sandbox-lab). In the source checkout, `tools/pack_sandbox_languages.py` builds the pinned assets for `tools/windows_qa/offline.py`. The native test window lives in `tools/windows_qa/native_fixture.py`. [qa_qualification.py](../../supervisor/qa_qualification.py) compares guest observations for both Windows labs.

[owner_checks.py](../../supervisor/owner_checks.py) records owner acceptance of final QA gaps. [quick_setup.py](../../supervisor/native_qa/quick_setup.py) coordinates independent setup workers. [qa_activity.py](../../supervisor/qa_activity.py) records QA activity and resolves the per-project Assisted QA preference. [qa_feedback.py](../../supervisor/qa_feedback.py) handles read-only Engineering feedback. [final_qa.py](../../supervisor/final_qa.py) dispatches actual observations for a focused check or integrated final verification. [readiness.py](../../supervisor/native_qa/readiness.py) owns setup and health checks. [browser_console.py](../../supervisor/native_qa/browser_console.py) owns QEMU console transport and operator handoff. See [Infrastructure and final testing](../infrastructure-042.md).

## Development checks

The development checkout contains `.github/complexity.py`, `.github/test_complexity.py` and `.github/requirements-complexity.txt`. The regression workflow runs the check against Python files in the installer inventory. The [development guide](../development.md#complexity-check) covers measurement and limits. The runtime has no new dependency.

## Current v2 boundary

This is the current file ownership map for the deterministic v2 sprint workflow. Use the linked topical references for behavior and contracts. Product source, runtime assets and operator control files belong outside the Supervisor source tree. Prior v0.3.x files and generated plans are described by the [compatible historical reference](https://github.com/benamatic/supervisor/blob/v0.3.13/documentation/reference/files.md).

| Responsibility | Current owner | Reference |
| --- | --- | --- |
| Common CLI and authenticated service | [tools/supervisor.py](../../tools/supervisor.py), [local_service.py](../../supervisor/local_service.py), [service_web.py](../../supervisor/service_web.py) | [CLI](cli.md), [dashboard](dashboard.md) |
| Conversational intake and exact reviewed approval | [tools/onboard.py](../../tools/onboard.py), [project_intake.py](../../supervisor/project_intake.py), [intake_assurance.py](../../supervisor/intake_assurance.py), [project_contract.py](../../supervisor/project_contract.py) | [Intake](intake.md) |
| Deterministic one-sprint progression and state | [agency.py](../../supervisor/agency.py), [sprint_loop.py](../../supervisor/sprint_loop.py), [sprint_state.py](../../supervisor/sprint_state.py), [sprint_steering.py](../../supervisor/sprint_steering.py) | [Architecture](../architecture.md), [execution](execution.md) |
| Exact runtime, role invocation and scope | [sprint_runtime.py](../../supervisor/sprint_runtime.py), [project_runner.py](../../supervisor/project_runner.py), [codex_access.py](../../supervisor/codex_access.py), [project_scope.py](../../supervisor/project_scope.py), [project_scratch.py](../../supervisor/project_scratch.py) | [Execution](execution.md), [engines](engines.md) |
| Conversational workflow and routing | [workflow_design.py](../../supervisor/workflow_design.py), [engineering_flow.py](../../supervisor/engineering_flow.py), [branch response](../../supervisor/schemas/engineering_branch.json) | [Dashboard](dashboard.md#engineering-workflow) |
| Engineering planning, team workflow and criterion allocation | [engineering_methods.py](../../supervisor/engineering_methods.py), [engineering_plan.py](../../supervisor/engineering_plan.py), [team schema](../../supervisor/schemas/engineering_team.json), [roadmap proposal](../../supervisor/schemas/engineering_roadmap.json) | [Agent roles](agents.md) |
| Engineering and constitution | [engineering.py](../../supervisor/engineering.py), [engineering template](../../supervisor/templates/engineering.txt), [constitution](../../supervisor/templates/engineering_constitution.md) | [Agent roles](agents.md) |
| Independent functional QA | [functional_qa.py](../../supervisor/functional_qa.py), [legacy observation plan](../../supervisor/legacy_intake_plan.py), [behavior assessment](../../supervisor/schemas/qa_behavior_review.json), [inspection fallback](../../supervisor/schemas/qa_gap_review.json), [functional QA template](../../supervisor/templates/functional_qa.txt), [local_observation.py](../../supervisor/local_observation.py), [observation_evidence.py](../../supervisor/observation_evidence.py) | [Contracts](contracts.md), [execution](execution.md) |
| Temporary intelligent recovery | [blocker_recovery.py](../../supervisor/blocker_recovery.py), [blocker recovery template](../../supervisor/templates/blocker_recovery.txt), [sprint_loop.py](../../supervisor/sprint_loop.py) | [Sprint workflow](../sprint-workflow.md), [CLI](cli.md) |
| Final evaluation and delivery | [completion.py](../../supervisor/completion.py), [observation_evidence.py](../../supervisor/observation_evidence.py) | [Execution](execution.md), [sprint workflow](../sprint-workflow.md) |
| Journaled lifecycle and limits | [governance.py](../../supervisor/governance.py), [runner.py](../../supervisor/runner.py), [inventory.py](../../supervisor/inventory.py), [retention.py](../../supervisor/retention.py) | [Execution](execution.md), [operations](../operations.md) |
| Dashboard and metrics | [dashboard_data.py](../../supervisor/dashboard_data.py), [kpi_projection.py](../../supervisor/kpi_projection.py), [service_web.py](../../supervisor/service_web.py), [app.js](../../supervisor/dashboard_static/app.js), [operations.html](../../supervisor/dashboard_static/operations.html) | [Dashboard](dashboard.md) |
| Engine selections | [agent_settings.py](../../supervisor/agent_settings.py), [engine_settings.py](../../supervisor/engine_settings.py), [engines.py](../../supervisor/engines.py), [engine_probe.py](../../supervisor/engine_probe.py) | [Engines](engines.md) |
| Explicit runtime binding and native QA | [tools/bind_execution.py](../../tools/bind_execution.py), [project_intake.py](../../supervisor/project_intake.py), [native_qa/integration.py](../../supervisor/native_qa/integration.py), [native_qa/manager.py](../../supervisor/native_qa/manager.py), [native_qa/guest_jobs.py](../../supervisor/native_qa/guest_jobs.py) | [Native QA](../native-qa.md), [native modules](native-modules.md) |
| Reviewed legacy migration | [tools/migrate_v03.py](../../tools/migrate_v03.py), [migrate_v03.py](../../supervisor/migrate_v03.py), [migration receipt schema](../../supervisor/schemas/migration_receipt.json) | [CLI](cli.md#migration-from-v03x) |
| Versioned installation | [tools/install_supervisor.py](../../tools/install_supervisor.py), [release inventory](../../.supervisor-release.json) | [CLI](cli.md#local-installation-and-supporting-tools) |

## Current contract schemas

[supervisor/schemas](../../supervisor/schemas) contains the authoritative definitions. Key v2 schemas cover the project contract and profile, approval and assignment binding, sprint state, Engineering assignment/result, functional QA assignment/result and observation request/receipt, blocker recovery assignment/result and recovery action/knowledge, completion, migration receipt and intake investigation. See [schema fields](schema-fields.md) for exact names and structure. Legacy schemas retained in this directory do not define the new sprint coordinator.

## Supporting paths

The [native module map](native-modules.md) covers provider setup, build and observation, native contracts, leases and optional recovery infrastructure. The [operator tools map](tools-modules.md) lists active and retained tool entry points. The [test reference](tests.md) identifies directly relevant focused checks. The [examples](examples.md) describe fixture material and private generated artifacts.

## Versioned installation

The source inventory, installer and installed launcher are the content-addressed distribution boundary. A reviewed exact candidate and package evidence must agree. Package changes should update the manifest through the installer owner. A previous installed package retains its identity when a newer source checkout changes. The Git worktree is not the project's private control root.

## Historical v0.3.x reference

The retired fixture dispatcher, speculative proposal cycle, autonomous policy and compiled-plan approval are not entry points for the v2 workflow. Some reviewed older helpers and readers remain to support compatible profiles, evidence migration or controlled historical experiments. Use the pinned [v0.3.13 source map](https://github.com/benamatic/supervisor/blob/v0.3.13/documentation/reference/files.md) for exact historical paths and the original release for execution of compatible legacy projects.
