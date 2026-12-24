# Intake and planning internals

## Session handoff

The session agent supplies the full objective and available evidence. A concise handoff records source identity, checkpoint, outstanding work, permissions, tooling and unknowns. Use `--spec` for the milestone, `--acceptance-matrix` for structured cases, and repeat `--reference` for targeted documents. Inputs must be nonsecret. The [user guide](../user-guide.md) covers invocation.

`onboard.select_workspace` chooses the control path for a current-root adoption. It uses a source-path hash under the user's Supervisor projects directory. `onboard.init` writes kickoff guidance and discovery state without replacing existing guidance. `adoption.layout` rejects overlapping source and control directories and detects an existing profile.

## Evidence and scope

`adoption.inventory` uses `adapter.source_names` and `snapshot` for the same identity used during execution. It limits inventory to 5000 files, rejects links and sensitive paths, and bounds text excerpts to 64 KiB per file and 1 MiB total. Explicit intake documents are separately fingerprinted. Secret-like lines and token patterns are redacted in source excerpts. These filters cannot guarantee that arbitrary text contains no private information.

The structured matrix accepts an array or an object with `cases` or `requirements`. Each row needs a unique nonempty ID. `matrix_requirements` preserves that ID and the remaining row fields as requirement text. Scope extraction can add distinct outcomes supported by other evidence. It records assumptions and consequential questions.

## Sprints and compilation

`onboarding_plan.propose` sends the full milestone and supplied acceptance IDs to
the planner together. The planner adds distinct outcomes from the specification,
groups related requirements into sprints and records genuine dependencies.
A requirement may span multiple sprints. The authorized product root is the
default scope. Engineering selects files and QA selects tests during execution.
Explicit path restrictions and project ownership boundaries still apply.

The plan records unavailable acceptance prerequisites separately from engineering
sprints. Eligible engineering can proceed while live acceptance remains open.
The planner records assumptions and asks for consequential missing authority or
intent. `planning-progress.json` preserves the proposed plan and input identity.

`adoption.review` validates coverage, dependencies and source boundaries for delegated
version 3 plans. The planner handles semantic organization in one request. Delegated approval
records authority, source identity and plan hash. `approved_plan.render` checks
coverage and dependencies and compiles the existing profile. Delegated launch
enters `serve`. Existing plans with protected or native checks remain supported.

## Resumption

Continuation checks the saved objective, source and document hashes. Changed inputs require a reviewed revision. A clarification can resolve outstanding planning questions before approval. Preserve the existing workspace and inspect the recorded errors before retrying.
# Focused sprint requests

The adoption planner uses one sprint when the client explicitly requests a
single focused sprint. The sprint retains the complete milestone and leaves
the independent observer choice to execution.
