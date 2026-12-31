# Supervisor documentation

## Local reliability work

See [intake checks](reference/intake.md), [command and browser evidence](reference/execution.md), [Windows account journeys](infrastructure-042.md) and [focused evidence](implementation-status.md).

## v0.4.9

Use the [standalone QA Testing Lab](qa-testing-lab.md) for natural-language tasks on hidden Windows guests.

New intake reviews a [definition of success](reference/contracts.md). After approval, [Engineering proposes a roadmap](sprint-workflow.md) and Supervisor validates criterion coverage before implementation. See [team settings](reference/agents.md) and [verification scope](implementation-status.md).

See the [Windows QA execution plan and evidence](qa-execution-plan.md) for grouping, readiness, deployment and model-call limits.

## v0.4.7

See the [release notes](../RELEASE-NOTES.md) for the Windows setup changes, [image preparation](infrastructure-042.md#building-a-windows-base) for prerequisites and [dashboard guide](reference/dashboard.md) for onboarding and Engine controls.

The [complexity check](development.md#complexity-check) covers the distributed Python source. See [implementation status](implementation-status.md) for measurements and the scope of the evidence.

## v0.4.4 release

Start with the [project picker](public/quickstart.md) or [shared infrastructure](infrastructure-042.md#shared-infrastructure-in-044). A project name is required on new submissions. Existing approvals remain valid under their original conditions.

## v0.4.2

Start with [Infrastructure and final testing](infrastructure-042.md) for the dashboard, QEMU prerequisites, QA-only recovery and local delivery with testing gaps. The [implementation status](implementation-status.md) separates synthetic coverage from live qualification.

## v0.4.1 onboarding included in 0.4.2

See [intake and independent review](reference/intake.md), [protected observations](reference/execution.md), [verification status](implementation-status.md) and [release notes](../RELEASE-NOTES.md). The underlying v2 sprint workflow continues to apply.

## Workflow inherited from v0.4.0

Supervisor's current workflow uses one canonical project contract, exact reviewed approval, deterministic serial sprint execution, constitution-guided Engineering, Independent QA, bounded recovery and final candidate acceptance. Start with the [sprint workflow](sprint-workflow.md) for the implemented lifecycle and [implementation status](implementation-status.md) for observed evidence and remaining qualification.

The v0.4.0 core release is intended for the owner's manual evaluation. Windows and Linux applications are the focus of future complex workload testing. The operator dashboard is a local browser interface. Additional product providers and coding-engine integrations have separate future qualification scope.

## Start here

| Reader | Reading path |
| --- | --- |
| New user | [Getting started](getting-started.md), [project guide](user-guide.md), [operator dashboard](reference/dashboard.md) |
| Operator | [Operations and recovery](operations.md), [command reference](reference/cli.md), [native QA](native-qa.md) |
| Developer | [Architecture](architecture.md), [development](development.md), [contracts](reference/contracts.md), [file reference](reference/files.md) |
| Onboarding decisions | [Agent-generated choices](reference/intake.md), [dashboard](reference/dashboard.md), [v0.5.0 acceptance](roadmap.md#v050-onboarding-acceptance) |
| Engineering agent | [Product goals](product-goals.md), [engineering constitution](../supervisor/templates/engineering_constitution.md), [agent roles](reference/agents.md), [roadmap](roadmap.md) |

The curated [public documentation](public/index.md) provides the quickstart, how-to guides, state and command reference, [capability status](public/capabilities.md), and governance overview. See [release notes](../RELEASE-NOTES.md) for the change history.

## Current technical reference

- [Intake and exact approval](reference/intake.md)
- [Contracts and configuration](reference/contracts.md) and [schema fields](reference/schema-fields.md)
- [Execution, verification and evidence](reference/execution.md)
- [Module ownership](reference/modules.md), [file map](reference/files.md), [core modules](reference/core-modules.md) and [operator tools](reference/tools-modules.md)
- [QA and native contracts](reference/native-contracts.md), [native modules](reference/native-modules.md) and [native QA](native-qa.md)
- [Reusable Independent QA tools and evidence limits](qa-toolset-status.md)
- [Dashboard and HTTP API](reference/dashboard.md), [execution engines](reference/engines.md)
- [Examples and artifacts](reference/examples.md), [focused verification](reference/tests.md), [technology stack](technology-stack.md)

## Historical and planning material

Development checkouts contain the v0.4.0 re-architecture, detailed implementation plan, machine-readable acceptance matrix, engineering-constitution research, autonomous-project-completion research, and private handoffs. Their historical scope and evidence dispositions are preserved. The current core manual-candidate decision and later qualification scope are recorded in the implementation plan and status. These private development artifacts need not be present in an installed release.

Use the documented compatible pinned v0.3.x release or the separately reviewed migration workflow for an older profile. Historical [core-continuity](core-continuity.md) observations retain the version and project boundary in which they were measured.

## Maintaining this collection

Update the canonical reference and evidence status alongside behavior changes. Refresh the file map when owners or paths move. Public examples use generic locations and no credentials, tokens or private project information. Store actual project plans, handoffs and proof in the operator's control workspace. Keep current instructions distinct from historical evidence. The site uses `mkdocs.yml` and the `documentation/public/` collection.
