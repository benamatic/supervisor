# Supervisor

Supervisor is a local agentic software-engineering system that takes a project from a conversational objective through delivery and independent testing. It coordinates coding agents, preserves the approved scope, and keeps work moving through implementation, verification, repair and recovery.

## What Supervisor does

- **Onboard a project.** Describe a new product or an existing project's remaining milestone. Supply specifications, acceptance criteria, repository locations and other relevant context. Supervisor investigates existing source and prepares a structured contract for review.
- **Approve once, then execute.** Review the requirements, acceptance criteria, permissions and scope. Engineering plans the work after approval. Approve the exact reviewed contract to start the authorized workflow.
- **Engineer the product.** Engineering chooses an appropriate implementation approach, from a straightforward change to bounded parallel work. It follows the six-principle [Engineering constitution](supervisor/templates/engineering_constitution.md), centered on maximum required functionality with minimum necessary architectural complexity.
- **Verify independently.** Independent QA selects the simplest sufficient trusted observation of actual approved behavior against the delivered candidate. It reports defects and missing prerequisites with evidence.
- **Continue to completion.** The deterministic Supervisor dispatches one original sprint at a time, handles corrective steering and temporary recovery, and evaluates the final candidate against the approved contract.

## Get started

### Prerequisites

- Python and Git.
- An installed, authenticated Codex CLI. Codex is the execution engine for v0.4.10.
- A suitable local workspace and authorized runtime for the product you want to build. Windows is the currently exercised Supervisor coordinator environment. Windows and Linux are the focus of subsequent complex application testing, with existing approved VM resources when native verification is required.

Supervisor's local operator dashboard runs on a Python loopback HTTP server and requires no Docker, frontend build or VM simply to open it.

### Start from source

From the Supervisor repository, open PowerShell and create a dedicated control anchor:

```powershell
New-Item -ItemType Directory -Path "D:/Projects/my-project-control" -Force
python -B tools/supervisor.py serve --workspace "D:/Projects/my-project-control"
```

Open the private **Operator dashboard** link printed in the terminal. It is single-use and expires. Keep the control anchor separate from the product source. On Windows, Supervisor's default managed control data lives under `%LOCALAPPDATA%/Supervisor`; the product location and installation prefix can be on another drive. Size the actual control, staging and product storage before running a large project.

### Install from a sealed local distribution

Download the [v0.4.10 release ZIP](https://github.com/benamatic/supervisor/releases/download/v0.4.10/supervisor-v0.4.10.zip), extract it, create the control anchor as above and install into a separate directory:

```powershell
python -B tools/supervisor.py install --prefix "C:/Tools/Supervisor"
python -B "C:/Tools/Supervisor/supervisor.py" serve --workspace "D:/Projects/my-project-control"
```

The installer verifies the exact release inventory and retains content-addressed release directories. Keep the installation separate from product workspaces. A compatible older release can remain available for a historical profile.

## Use Supervisor

In **Onboarding**, enter a project name and describe what you want to build. Choose **+** to add a source, target, references or files. Press **Enter** in the description or select **↑** to submit for review. Use **Shift+Enter** for a new line. Onboarding shows progress in place of the form until the queue is clear.

Choose an existing project in **Workspace**. A name is a display label, so two projects can share a name without sharing data. To find an older workspace, choose **Open control folder** and select its original control anchor. Switching never submits or approves an intake.

Select **Auto mode** for hands-off planning up to final review. Supervisor uses reversible defaults and keeps restricted operations gated. A planning-only draft offers **Request local execution plan** for a fresh review. Starting work always requires your approval of the exact contract.

1. Enter your objective in the **Onboarding** view. Optionally specify an existing local product root or HTTPS GitHub repository URL and attach supporting material. Specify a product location explicitly if it must live on a particular drive.
2. Review the proposed requirements, sprint order, acceptance criteria, authorized scope and any missing prerequisites. Supply consequential clarifications when needed.
3. Open the human-readable contract and approve its exact current hash. A correction creates a new review and requires its approval.
4. Follow progress in **Supervisor**, **Engineering Teams** and **Independent QA**. You can pause, resume or stop work and resolve a genuine blocker through the scoped operator-response workflow.
5. In **Independent QA**, select a run to view progress, checks and logs. Review launch instructions and any untested criteria before using the deliverable.

If a dashboard link expires while the service is running, obtain a fresh one:

```powershell
python -B tools/supervisor.py operator-link --workspace "D:/Projects/my-project-control"
```

The same workflow is available through commands. With the local service running:

```powershell
python -B tools/supervisor.py submit --workspace "D:/Projects/my-project-control" --name "Inventory" --objective "Build a small local inventory application"
python -B tools/supervisor.py status --workspace "D:/Projects/my-project-control"
```

After reviewing the actual intake ID and SHA-256, substitute the returned values in the approval command:

```powershell
python -B tools/supervisor.py approve --workspace "D:/Projects/my-project-control" --intake-id "ID" --sha256 "HASH"
```

Use the [command reference](documentation/reference/cli.md) for clarification, runtime selection, recovery, release-check and direct compatible-profile operation. For a headless workflow, see the [project guide](documentation/user-guide.md).

## Architecture

| Responsibility | Owner |
| --- | --- |
| Universal onboarding and contract review | Intake |
| Scheduling, assignment identities, progress and final acceptance | Deterministic Python Supervisor |
| Technical implementation and integration | Engineering |
| Independent criterion-target observations | Independent QA |
| QA diagnostics and interaction script repair | Optional QA recovery agent |

Engineering operates on a scoped candidate. Supervisor owns admission, promotion and state. QA independently evaluates the candidate. A failed observation returns the original sprint for repair; genuine blockers retain the work and require verified recovery or a precise operator response. Completion requires applicable independent evidence and a usable delivery record.

## v0.4.10 status and scope

Engineering can request feedback while it works. Final QA separately verifies the approved criteria. The pre-release build completed ten consecutive fresh projects on one host. See [verification scope and known limits](documentation/implementation-status.md#v0410-release-evidence).

The [QA Testing Lab](documentation/qa-testing-lab.md) runs from the source checkout. Give Independent QA a task and watch its hidden Windows guest without onboarding a product.

Windows QEMU setup reuses compatible QCOW2 bases or restores a fresh Windows image from installation media without Packer. See the [release notes](RELEASE-NOTES.md) for setup timings and the new onboarding and Engine controls.

Set up [Windows Sandbox or QEMU](documentation/infrastructure-042.md#windows-testing) under Infrastructure. Choose your default for Windows desktop checks. Sandbox runs on a private desktop and offers a read-only preview in Independent QA. QEMU supplies independent host captures. Owner checks can resolve eligible testing gaps on a verified local delivery. See the [development guide](documentation/development.md#complexity-check) for the Python complexity limits and reproduction steps.

Start with a short objective and references. Supervisor infers a product and independently reviews its proposed contract. You approve the exact scope and permissions before work begins.

Open **Infrastructure** to configure QEMU, check readiness and observe a VM in the browser. New contracts run Independent QA on the integrated candidate. Compatible desktop checks share one plan and review. Each criterion has its own result and evidence. Optional Assisted QA is a project setting. See the [Windows QA guide](documentation/qa-execution-plan.md). Supervisor owns product repairs, smaller tasks and redesign.

**Delivered** can include disclosed testing gaps when the approved policy allows them. **Completed** requires independent evidence. A missing test never grants release readiness. Existing contracts retain their approved checkpoints. Single-screen Windows qualification passed 190 tool checks. Complex workloads still need project-specific verification.

A simple local application can execute with ordinary local QA. Explicit Windows or Linux native behavior requires a compatible reviewed resource, real provider observations and the approved criterion/target mapping. Additional provider workloads and coding engines have separate qualification scope. Existing v0.3.x profiles require their compatible pinned release or an explicitly reviewed conversion.

See [implementation status](documentation/implementation-status.md) for current evidence and [capabilities](documentation/public/capabilities.md) for scope and limitations.

## Documentation

| Guide | Contents |
| --- | --- |
| [Quickstart](documentation/getting-started.md) | Install, run and begin a project |
| [Project workflows](documentation/user-guide.md) | New and existing projects, review and approval |
| [Operations and recovery](documentation/operations.md) | Status, control, blocked work and evidence |
| [Infrastructure and final QA](documentation/infrastructure-042.md) | Guided QEMU setup, browser console, run history and optional QA recovery |
| [Windows and Linux native QA](documentation/native-qa.md) | Reviewed native resources and independent observations |
| [Architecture](documentation/architecture.md) | Departments, state ownership and workflow |
| [Technical reference](documentation/README.md) | Contracts, schemas, commands, source owners and dashboard |
| [Roadmap](documentation/roadmap.md) | Core direction and future work |
| [Release notes](RELEASE-NOTES.md) | Changes and release history |

Licensed under [MIT](LICENSE).
