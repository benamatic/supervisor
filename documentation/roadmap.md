# Supervisor roadmap

Supervisor's goal is to turn a project roadmap into completed, independently verified software through a single conversation with a coding agent. See the [product goals](product-goals.md) for the intended experience.

This roadmap is the product-level backlog. Each item has a stable ID and an observable completion condition. Current results and limitations are recorded in [implementation status](implementation-status.md). See the [capability status](public/capabilities.md) for the current supported release scope.

## Core continuity and snapshot delivery

The v0.3.13 scope covers CORE-01–06, including reviewed architectural recovery,
functional QA boundaries and resumed snapshot engineering. The
[core continuity](core-continuity.md) page describes the implementation.
v0.3.14 retains the cumulative snapshot development acceptance and S315-19
hotspot review. v0.3.15 requires the frozen end-to-end delivery and actual
Windows and Linux disk and volatile-session rollback acceptance.

## v0.3.10 evidence

A neutral VM-management milestone completed with Codex and Linux QEMU TCG. The corrected native-only rebind continuation reused local evidence without fresh local workers. Other accelerators and live execution engines remain outside this verification scope.

The current closure proof also exercises automatic staged QA continuation, reviewed task splitting and exact pytest case reuse. Windows live dynamic acceptance and further aggregate simplification remain open.

## Independent QA correction

The v0.3.12 milestone separates engineering promotion from independent
functional acceptance under a reviewed plan policy. The [QAD plan](v0.3.15-independent-qa-decoupling-plan.md)
defines its six gates. Full snapshot rollback on both platforms and the
cumulative C315, E11 and S315 gates remain in the v0.3.15 roadmap.

## Current priorities

| ID | Priority | Product outcome | Status | Complete when |
| --- | --- | --- | --- | --- |
| SUP-01 | P0 | Reliable agency releases | In progress | Supervisor has a reconciled release checkpoint with focused evidence for the supported workflow. |
| SUP-02 | P0 | Autonomous project completion | Demonstrated | An existing project can be adopted, planned, implemented and independently verified through completion without manual task dispatch, preserving the full requested scope. Broader projects still require evidence under SUP-04. |
| SUP-03 | P0 | Intelligent independent QA | In progress | QA independently exercises actual application behavior on the required web, Windows, Linux, Android and iOS environments, with verified results for the delivered candidate. |
| SUP-04 | P0 | Reliable complex project onboarding | In progress | Representative complex projects retain all requirements and acceptance criteria, identify real prerequisites, proceed with eligible work and complete the requested milestone. The broader onboarding benchmark remains paused pending the owner's direction. |
| SUP-05 | P0 | Reliable platform provisioning | In progress | Supported test environments can be prepared on a fresh host, validated, reused and cleaned up with minimal operator intervention. Windows and Linux QEMU restricted builds and independent visual QA are verified on the recorded Windows host. Wider host and mobile gates remain open. |
| SUP-18 | P0 | Reproducible infrastructure as code | In progress | Version-controlled infrastructure definitions produce verified, reusable golden images and prepared toolchains. Clean build and independent QA environments deploy rapidly without repeated setup or AI decisions. Unchanged infrastructure is reused, deliberate updates are verified, and failures preserve previously valid resources. Milestone brief and Windows integration evidence |
| SUP-06 | P0 | Reliable recovery and release decisions | In progress | Interrupted work resumes safely, completed work is retained, and release requires current independent evidence. Uninterrupted recovery has been demonstrated for a focused Linux application. |
| SUP-07 | P1 | Installable Supervisor application | In progress | Users install, update and diagnose a versioned Supervisor release outside their projects, with a simple first-run setup. |
| SUP-08 | P1 | Consistent in-harness onboarding | Planned | A user can install the Supervisor plugin, open a project and delegate an objective in conversation. Existing and new project workflows, clarification, approval, status, pause and resume work consistently. |
| SUP-09 | P1 | Codex execution integration | Planned | Codex users can install the plugin and complete a real milestone using Codex for planning, engineering and independent review through the common Supervisor workflow. Existing Codex execution is demonstrated today. |
| SUP-10 | P1 | Claude Code execution integration | Planned | Claude Code users can install the plugin and complete a real milestone with Claude Code as the execution engine. |
| SUP-11 | P1 | OpenCode execution integration | Planned | OpenCode users can install the plugin and complete a real milestone with OpenCode as the execution engine. |
| SUP-12 | P1 | VS Code and GitHub Copilot execution integration | Planned | VS Code users can install the plugin and complete a real milestone with the GitHub Copilot harness. The same workflow is available from Copilot CLI. |
| SUP-13 | P1 | Cursor execution integration | Planned | Cursor users can install the plugin and complete a real milestone with Cursor's coding agent as the execution engine. |
| SUP-14 | P1 | Configurable execution engines | In progress | Users choose a default harness and model, optionally assign different engines to agency roles, and receive clear readiness and usage information. All engines uphold the same scope, approval and verification requirements. |
| SUP-15 | P1 | Cross-platform Supervisor operation | Planned | Supported workflows run safely on Windows, Linux and macOS, with clear prerequisites and access to the appropriate test environments. |
| SUP-16 | P1 | Public plugin distribution | Planned | Supported integrations have documented install and update paths, release packages and directory listings where publisher access and approval are available. |

## Roadmap maintenance

- **Planned** means the outcome is future work. **In progress** means implementation or focused proof exists and outstanding acceptance remains. **Demonstrated** means the stated completion condition has been observed within the documented scope. **Blocked** means an outstanding prerequisite prevents further eligible work.
- Priorities guide sequencing. Independent work can proceed while another outcome awaits resources. Update status as evidence changes, retaining unresolved requirements.
- Record detailed evidence, project-specific findings, implementation decisions and local operating information in the appropriate supporting records. Keep this page suitable for sharing and reviewing regularly.
- Maintain the [documentation index](README.md) and canonical references alongside behavior changes. Review the [development guide](development.md) for focused validation and the [implementation status](implementation-status.md) for the evidence behind this roadmap.

The three-stage onboarding milestone is tracked for v0.3.9 under SUP-04,
SUP-05, SUP-06 and SUP-08. Live additional-engine acceptance remains the
v0.4.0 follow-up under SUP-10 through SUP-14.

### v0.3.9 completion checkpoint

Retain SUP-04, SUP-05, SUP-06 and SUP-08 in progress until current integrated
native, evidence reuse, handoff and operator acceptance are demonstrated.

## v0.3.10

v0.3.10 includes demonstrated scoped complex-project progress, bounded read-only QA continuation, selective QA and VM-oriented live acceptance. Broader automatic recovery, current Windows dynamic proof and aggregate simplification remain open. Alternate live engines remain in v0.4.0.

The v0.3.10 closure work targets bounded QA continuation, compatible ordinary evidence and truthful fresh-versus-retained metrics. Current Windows dynamic native acceptance remains open pending an independently owned compatible resource.

## v0.3.11 development

Integrated greenfield planning, task-scoped prerequisites, independent local
checks, comparable metrics, and bounded safe recovery are being exercised
through a demanding new cross-platform milestone. The scoped local
continuation and readiness improvements have observed evidence. Actual
Windows/Linux full-session feasibility, candidate-bound native acceptance,
aggregate complexity reduction and current installed release verification
remain open.
