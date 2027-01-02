# Working with Supervisor

Read the [documentation index](documentation/README.md), [product goals](documentation/product-goals.md),
[roadmap](documentation/roadmap.md) and [implementation status](documentation/implementation-status.md)
before changing Supervisor. Use the [file reference](documentation/reference/files.md) to locate
the owning component and its canonical reference. Update the relevant pages and evidence
status when behavior changes. Historical handoffs retain their original context.

If the user asks you to use this repository to build, finish or adopt a product,
follow [the project onboarding guide](docs/project-onboarding.md). Read the
entire requested project milestone and any existing plan, acceptance matrix,
issue ledger, prior checkpoint and handoff before creating or changing a profile.

The current session owns project context. Locate the actual product from its manifests, repository files and the user's instructions. Use the current product root when Supervisor is cloned inside it. Keep the control anchor and product source disjoint, and provide the actual milestone brief, acceptance matrix, nonsecret session handoff and targeted references.

- Submit one conversational objective through `tools/supervisor.py onboard --workspace CONTROL --name NAME --objective TEXT`. For an existing product add `--location ROOT_OR_GITHUB_URL`; omit the location for a new managed source. Support complete `--spec`, `--acceptance-matrix`, `--handoff`, repeated `--reference` and optional attachments. Use an explicitly reviewed `--runtime-profile` when available.
- Reconcile the generated canonical contract, original IDs and criterion targets, roadmap and full context against the requested milestone. Answer corrections from the conversation and project evidence first using `--intake-id ID --reviewed-sha256 HASH --clarification TEXT`. Ask only for consequential unresolved intent or authority.
- Explicitly approve the exact current reviewed hash using `--intake-id ID --approve HASH`. The approval starts the ordinary local workflow only within authorized scope. A changed review requires fresh approval.
- Resume an existing compatible v2 profile through the normal service or raw agency boundary. For a v0.3.x profile use its pinned compatible release or a separately reviewed `migrate-v03` conversion; preserve original milestone obligations and history.
- For continuous execution use `serve` or uncapped `resume`. Monitor current original sprint status and outstanding criterion proof. Stop on user direction, verified completion or a concrete all-work blocker. Honor stop and reconciliation controls.

When developing Supervisor itself, follow the existing architecture and tests.
Keep the project source, operator-owned contracts, credentials, runtime, and
supervisor state within their respective established boundaries.

Apply the [engineering constitution](supervisor/templates/engineering_constitution.md)
to Supervisor development and Engineering assignments. Maintain the deterministic
one-active-sprint coordinator, exact approval, independent criterion-target QA,
verified recovery and final evidence boundary. See the [sprint workflow](documentation/sprint-workflow.md) and [final testing guide](documentation/infrastructure-042.md).
Windows QA targets one display and 38 tools. Keep Sandbox and QEMU independently selectable and honor the configured default for new checks.

The current development version is v0.4.10. Complex
application validation focuses on Windows and Linux VMs when actual
approved behavior requires them. Codex is the current engine; additional engine
and broader platform qualification are deferred. Do not provision or launch
Docker or other providers merely to qualify the Supervisor core. Existing
approved project obligations and required Independent QA continue to apply.

## Testing preference

The user strongly dislikes extensive regression testing and has repeatedly asked
to avoid it. When developing or auditing Supervisor, keep validation short and
directly relevant to the requested outcome. Prefer one focused demonstration
through the actual entry point and only the specific regression checks needed
to establish correctness. Do not run full test suites, broad CI workflows, long
benchmarks, or repeated test campaigns unless the user explicitly requests them.
If a check fails, diagnose and correct the failure, then rerun the affected check.
Prioritize a working end-to-end result and report any remaining uncertainty
honestly. During supervised project execution, honor the project's approved
acceptance criteria and verification gates.
