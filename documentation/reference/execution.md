# Execution and evidence

## Dispatch

`agency.main` validates the profile, handles read-only commands and control signals, and takes ownership for execution. `run_agency` drives the coordinator. The source adapter enumerates files and hashes their contents. Project identities include a tree hash and a candidate ID derived from that hash. A Git working tree can include uncommitted and untracked files.

For project profiles, `routed.offered` combines approved tasks and admitted repairs, checks dependencies and prerequisites, then orders priority and queue. `fair_order` prevents one eligible queue from monopolizing dispatch. A task revision has its own attempt history. An already accepted task can still require revalidation after the source, requirement or gate changes.

`routed.requirements` synchronizes operator definitions with the ledger. Delivered requirements remain in the applicable regression floor. Superseded definitions retain history. A changed definition must carry a new version. The coordinator constructs a hashed task contract with baseline, scope, resources, acceptance and budgets.

## Engineering and promotion

The routed worker creates or consumes an isolated stage. Integration handles missing behavior and break-fix handles corroborated defects. Verification-only work can retain the baseline unchanged. Parallel engineering proposals are limited to compatible assignments; serial verification evaluates them against the current source.

The coordinator records the actual diff, checks scope and protects source identity. `project_runner` freezes command inputs and runs candidate commands in disposable copies through `isolated_worker`. The protected assertion host interprets restricted assertions and invokes candidate commands in the isolated worker. It records the expected test identities and actual calls. A count printed by candidate code cannot establish protected success.

High-risk changes and relevant repairs require independent review before promotion. A failed deterministic check cannot be waived by a reviewer. Promotion checks source identity and scope, records a journal and preserves backups. A concurrent source edit or changed reference revision can block promotion. Accepted evidence is bound to the candidate and gate configuration.

## QA and completion

`change_qa.select` combines changed paths, assigned requirements and dependencies. Reuse requires a complete reviewed boundary and validated original evidence. Unknown changes, incomplete mappings or changed gates widen checks. Final acceptance requires fresh full verification. Optional baseline observation permits only previously observed supported unittest failures under its rules; protected checks and new failures still matter.

`qa_oversight.tick` schedules a bounded read-only audit against a copied accepted checkpoint. The worker produces evidence; the coordinator validates it and writes state. Findings require scoped, reproducible evidence before admission to break-fix. Critical verified findings can block affected promotion. Temporary diagnostics can corroborate a defect and bind repair replay, but cannot establish permanent acceptance coverage.

`qa_coverage.build` selects the accepted verification receipt for the exact checkpoint, verifies its hashes and worker identities, and builds the per-criterion proof index. Native proof is added only after its provider receipt verifies. The final reviewer cites all required proof keys. `release-check` rebuilds and checks the binding against current source and operator inputs. Missing, stale, failed or blocked proof prevents release.

QA-selected guest acceptance is executed before promotion and retained with the
candidate's native verification receipt. Final review receives the guest
observation, build receipt and committed promotion journal. An optional
operator `release_evidence` object supplies a `path` and `sha256` for a
candidate-bound preservation report. The report must match the promotion hash.
The coordinator checks referenced source and evidence hashes and archive metadata.
The reviewer assesses the report's stated observation limits.

Role output schemas constrain binding and context hashes to the coordinator's
expected values. Final-review schemas also constrain proof keys to the current
batch's approved index. The coordinator still validates the returned bindings.

## Durable records

| Record | Producer and use |
| --- | --- |
| `state.json` | Coordinator checkpoint, active ownership, attempts, blocks and decisions. |
| `requirements.json` | Routed requirement definitions, history, lifecycle and verification. |
| `lifecycle.sqlite` | Governance transition, phase and discovery events. Indexed reads support the dashboard. |
| `runs/cycle-*/task-contract.json` | Bound assignment and contract hash. |
| `runs/cycle-*/evidence/` | Frozen check plans, worker results, command logs and review evidence. |
| `runs/cycle-*/changes.json`, `changes.patch` | Stage changes relative to the baseline. |
| Promotion journal and backups | Coordinator recovery boundary for changes applied to source. |

Atomic writes use temporary files and replacement. SQLite event insertion checks transitions in a transaction. On interruption, recovery checks recorded worker and promotion effects. Uncertain effects require operator reconciliation. Read [operations](../operations.md) before acknowledging a recovery.

Final review receives a consolidated readable evidence index containing the
validated candidate, engineering and test records, native receipts, build
receipts and promotion or preservation records where applicable. The reviewer
judges behavior and supplies a rationale per criterion. Supervisor binds the
validated proof identities after a passing judgment and revalidates the index
at release. Missing or changed evidence prevents release.

## Guest readiness and scheduling

The idle scheduler watches the provider registration and native verification
receipts. A matching smoke-checked provider makes a blocked guest assignment
eligible for a live attempt. Registration alone cannot satisfy acceptance.
Promotion requires the approved requirement's candidate-bound guest receipt,
and final coverage revalidates it. Unrelated blocked requirements remain open.

When a desktop provider is unregistered, the routed task can finish its
independently configured guest build after deterministic checks. It records the
candidate, missing platforms and build receipts in `guest-provider-block.json`
and waits. Registration wakes the same service, which restores the staged
engineering result and validates the existing build against the candidate
inventory. The live guest probe runs before QA selects an observer. Pause, stop
and reconciliation controls apply throughout.

A failed measured readiness probe is classified as infrastructure failure.
The existing retry budget applies. An intact staged engineering candidate can
be restored for a guest retry. A missing prior observer attempt is valid when
failure happened before selection. Verified guest evidence can be reused for
an accepted identical candidate after receipt and policy validation. A
measured behavioral mismatch remains an engineering repair.
