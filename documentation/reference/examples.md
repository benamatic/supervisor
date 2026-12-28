# Examples and artifacts

## Source fixtures

| Path | Purpose |
| --- | --- |
| [examples/calculator/source](../../examples/calculator/source) | Small deliberately incorrect calculator used in historical disposable repair experiments. |
| [examples/adoption/reading-list](../../examples/adoption/reading-list) | Existing Python library, test and intake brief. |
| [examples/unified-qa](../../examples/unified-qa) | Neutral static browser playback fixture from earlier native experiments. |
| [examples/native-qa/commands.json](../../examples/native-qa/commands.json) | Historical native configuration illustration with placeholder resource identities. |
| [examples/calculator/tasks.json](../../examples/calculator/tasks.json) and [examples/onboarding/plan.json](../../examples/onboarding/plan.json) | Legacy task/plan-format fixtures. |

For manual v0.4.0 adoption, use a **disposable copy** of a small fixture and provide a clear objective and relevant specification via the [current intake command](cli.md#direct-conversational-intake). For a new application provide a conversational objective with testable expected outcomes. Review and approve the generated contract. The historical tasks and plan JSON are examples of earlier formats, not the canonical v2 project contract.

## Generated project records

The control directory is separate from the product source. Under its agency directory, intake maintains immutable evidence references, an intake record, canonical project contract revisions and HTML reviews. Explicit approval produces an approval receipt and bound v2 profile. The [intake reference](intake.md) identifies the exact ownership and storage rules.

The profile's state directory contains `state.json`, the criterion ledger, lifecycle events and per-cycle records under `runs/`. Role assignments, invocation receipts, candidate identity, engineering reports, QA observation requests/results, independent evidence, progress/recovery and final completion records remain linked to original sprint, project, contract and operation identity. Disposable stages can be removed by the retention policy; retained evidence remains verifiable. Native QA adds resource identities, leases and receipt artifacts under its own state area.

These files are controlled by the coordinator and operator review flow. Preserve them for recovery and audit. Treat logs, product copies, runtime installations and enrollment records as private. Do not commit credentials, certificates, guest disks or private project state. See [configuration and contracts](contracts.md) and [migration procedure](cli.md#migration-from-v03x) for compatible handoff.
