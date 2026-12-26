# Intake and planning internals

## Session handoff

The session agent supplies the full objective and available evidence. A concise handoff records source identity, checkpoint, outstanding work, permissions, tooling and unknowns. Use `--spec` for the milestone, `--acceptance-matrix` for structured cases, and repeat `--reference` for targeted documents. Inputs must be nonsecret. The [user guide](../user-guide.md) covers invocation.

`onboard.select_workspace` chooses the control path for a current-root adoption. It uses a source-path hash under the user's Supervisor projects directory. `onboard.init` writes kickoff guidance and discovery state without replacing existing guidance. `adoption.layout` rejects overlapping source and control directories and detects an existing profile.

## Evidence and scope

`adoption.inventory` uses `adapter.source_names` and `snapshot` for the same identity used during execution. It retains the complete source inventory without a planning file-count limit, rejects links and sensitive paths, and bounds text excerpts to 64 KiB per file and 1 MiB total. Large model contexts reference a separately fingerprinted inventory in the read-only intake directory. Source files are hashed as streams, with no planning file-size cutoff. Explicit oversized milestone, matrix and reference documents remain available through fingerprinted local data references rather than being truncated. Explicit intake documents are separately fingerprinted. Secret-like lines and token patterns are redacted in source excerpts. These filters cannot guarantee that arbitrary text contains no private information.

The structured matrix accepts an array or an object with `cases` or `requirements`. Each row needs a unique nonempty ID. `matrix_requirements` preserves that ID and the remaining row fields as canonical requirement text. Review checks the original text and explicit live-platform mappings in addition to the complete ID set. Scope extraction can add distinct outcomes supported by other evidence. It records assumptions and consequential questions.

## Sprints and compilation

`onboarding_plan.propose` sends the full milestone and supplied acceptance IDs to
the planner together. The planner adds distinct outcomes from the specification,
groups related requirements into sprints and records genuine dependencies.
A requirement may span multiple sprints. The authorized product root is the
default scope. Engineering selects files and QA selects tests during execution.
Explicit path restrictions and project ownership boundaries still apply.

The plan records unavailable acceptance prerequisites separately from engineering
sprints. When a sprint has acceptance-only blockers, a locally testable engineering
criterion carries the original IDs in `derived_from`. The compiler creates
independent verification-only assignments for pending original acceptance and
retains their exact definitions, dependencies and blockers. The independent QA
criterion for engineering measures the local behavior.
The planner records assumptions and asks for consequential missing authority or
intent. `planning-progress.json` preserves the proposed plan and input identity.
When no explicit or deterministic project test command is available, the planner
can propose literal pinned-runtime commands bound into the reviewed plan. Desktop
build proposals cite existing scripts and manifests and carry the named guest
build contract with any unresolved toolchain identity. They remain proposals
until an operator-authorized recipe and actual matching environment are bound.

If a draft has unassigned requirements, the planner receives the exact missing
definitions and existing sprint graph for a targeted assignment correction.
The valid draft and correction are recorded before recompilation. An invalid
correction stays blocked rather than discarding an obligation.

`adoption.review` validates coverage, dependencies and source boundaries for delegated
version 3 plans. The planner handles semantic organization in one request. Delegated approval
records authority, source identity and plan hash. `approved_plan.render` checks
coverage and dependencies and compiles the existing profile. Delegated launch
enters `serve`. Existing plans with protected or native checks remain supported.

## Resumption

Continuation checks the saved objective, source and document hashes. Changed inputs require a reviewed revision. An explicit operator commands file can provision a missing desktop build and QA binding for an already prepared delegated plan through `--continue-onboarding --commands-file PATH`. The coordinator verifies the plan and original project commands, binds only exact provider/build prerequisites, and keeps the prior profile record. Existing native policy changes require a reviewed revision. A clarification can resolve outstanding planning questions before approval. Preserve the existing workspace and inspect the recorded errors before retrying.
# Focused sprint requests

The adoption planner uses one sprint when the client explicitly requests a
single focused sprint. The sprint retains the complete milestone and leaves
the independent observer choice to execution. See the
[live sprint report](../implementation-status.md#completed-live-sprint-2026-12-23)
for the completed example.

### Windows infrastructure binding

Onboarding with `--native-qa-root` selects the persisted compatible Windows
registration. Both the approved guest build and deployment bind to the same
verified VM. An explicitly bound recipe with a different VM is rejected.
A failed or pending replacement blocks selection for that request. Independent
guest acceptance remains in the approved plan and candidate evidence.

### Automatic launch and preparation

Delegated adoption persists deterministic commands discovered from project
manifests and test layouts in the reviewed plan, including their candidate-relative
working directories. An explicit commands file can override discovery; paths are
resolved from that file before saving its contract. Additional required tools
can be selected from operator-authorized installations and pinned as read-only
toolchains. Use `--editable-path` to limit editable scope and retain explicit
matrix platform obligations. The compiler separates local sprints from desktop
acceptance-only work even when that provider is available. A compatible compiled
plan or prepared profile is reused on continuation. Incomplete preparations
remain available for inspection and may be retried without repeating planning.
Pinned read-only intake copies preserve the supplied document context for QA.
## Desktop target scope

Scoped adoption can select `--target-platform windows` or
`--target-platform linux` with optional `--allowed-platforms windows linux`.
The selected target is bound to the saved intake and approved plan. Conflicting
native acceptance remains an explicit scope conflict for review. Provider
selection is restricted to the selected target.

## Reviewed pre-profile resource replacement

An approved workspace without a profile can replace its native installation
and deployment VM through `tools/onboard.py --rebind-native-resources`.
Supply `--workspace`, `--binding-review`, `--commands-file` and
`--native-qa-root`. The review pins the source, plan, prior command and
installation identities, new command hash, installation and template.
The separate build contract and project commands must remain unchanged.
An explicitly reviewed replacement build VM additionally requires
`build_vm_sha256` for the normalized VM object in the review. Its
authenticated build role must authorize the same contract.
The authenticated build-role check runs before the selection is committed.
The old selection and failed attempts remain in the workspace.
Continue with `--continue-onboarding --prepare-only` after the rebind.
Prepared profiles use the existing reviewed profile binding workflow.

## Three-stage contract checkpoint (v0.3.9 development)

After reviewed compilation, the control workspace retains a version 1 project
contract under `agency/project-contracts/<identity>.json`. The active pointer
binds the contract to the original approved plan hash. It includes requirements,
checks, tasks, dependencies, capability intentions and intake provenance.
Compilation and approval remain authoritative. The catalogue identifies local
restricted execution and platform observation requirements; a requested
capability does not establish an available provider.

`agency/onboarding-stages.json` records stage transitions and previous
checkpoints. `--stage-status` reads them without launching agents or probes.
A prepared profile can explicitly measure restricted local readiness using
`--continue-onboarding --readiness-only`. Passing local probes retain a
configuration-bound receipt and hashed worker log under the profile state.
Preparation is distinct from measured readiness. Older profiles remain usable
and are identified as legacy approval when no versioned contract exists.

An explicitly scoped verification-only sprint retains the original acceptance
IDs without synthesizing an implementation criterion. The existing
verification-only task constraint forbids candidate edits. The planner still
separates local implementation from live acceptance when implementation is
required.

Preparation retains an immutable resource plan in
`agency/resource-plans/<identity>.json`. Its inputs include the approved
contract, selected runtime executable identity, command configuration and
native registration selection. The ordered operations identify runtime,
command, offline dependency, profile, and requested native role preparation.
The active resource plan and inputs are checked before applying preparation;
a changed command or runtime requires a fresh compatible plan.

When an already accepted task needs renewed verification on the same
candidate, the coordinator first uses the current candidate read-only under
the unchanged task contract. The protected checks and independent QA still
execute. An actual behavioral failure can require renewed engineering.

### Readiness disposition

A measured baseline product failure can remain eligible for repair. Incomplete
collection and unclassified command failures block the affected local readiness
probe. A configuration identity that cannot be established is reported as
unknown. Resume after reviewing the relevant resource and evidence.

For an approved greenfield brief with an empty product inventory and no
accepted work, readiness measures the restricted execution environment and
records the product baseline as not applicable before engineering. Product
tests and independent criterion evidence remain required for delivery.
When a matrix requirement expands to multiple platforms, an explicit external
prerequisite on the original requirement applies to each derived platform.
Provider readiness alone cannot discharge that separate prerequisite.

## Remaining-task splits

The reviewed migrate_plan --split-remaining operation validates unchanged milestone requirements, scope, prerequisites and dependency rewiring. Accepted tasks cannot be split. Review the proposed revision through the existing approval path.

The migration command also accepts `--native-policy PATH` for an approved native policy. Its checks must match the revised plan and its provider must be registered. Migration requires a quiescent profile and retains verified intake evidence.

After a reviewed plan migration, stage status and readiness select the active
profile's exact approved plan. The prepared contract records the current
delegation receipt and its verified hash, and preserves records of earlier
approved revisions. The task capability graph includes the approved live
requirements and platform-specific guest acceptance even when native roles
are unavailable. A local restricted readiness probe leaves those native
requirements pending until the approved native observations are verified.
## Ordinary command boundaries

Targeted ordinary commands require reviewed command digests, requirement mappings and complete dependency scopes. Missing or uncertain mappings retain full execution. Plan revisions preserve original requirement definitions and dependency scope.
