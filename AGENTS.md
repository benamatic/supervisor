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

The current session owns project context. Use the current project root when
Supervisor is cloned inside it. Separate product folders also work. Run
`tools/onboard.py` with the project folder as `--workspace` for neutral
kickoff guidance when intent is still unknown.
When the user describes a mostly finished project and asks to finish it, select
adoption automatically and infer the roadmap from existing evidence. The user's
request can authorize ordinary local planning and execution.

- If Supervisor was cloned inside the existing project's root, use that root as
  the product source. Run onboarding from the project directory with
  `--mode adopt --objective TEXT --delegate` and omit `--source` to use the
  current directory. Onboarding automatically chooses a separate control path
  and excludes its own nested checkout from the editable product inventory.
- Locate the actual product from its manifests, repository files and the user's
  instructions. Use the provided external source and document paths directly when
  the product lives elsewhere. Assemble supporting documents into a complete
  milestone brief when needed. Ask only when a consequential choice is unresolved.
- For an already prepared compatible profile, inspect its source, checkpoint,
  approved plan and remaining requirements. Resume it or use the documented
  plan revision workflow.
- For a fresh existing-project profile, use `tools/onboard.py --mode adopt`
  with the full objective and `--delegate` when local execution is authorized.
  The current session agent should write a concise nonsecret handoff from
  its existing context before invoking onboarding. Include the checkpoint,
  remaining milestone, permissions, constraints and available tooling.
  Resolve gaps from the conversation and project evidence first. Ask the
  user only about consequential intent or authorization that remains unknown.
  Omit `--source` in the product root. Supply `--spec` and
  `--acceptance-matrix` where available. Use `--handoff` for concise session
  context and repeat `--reference` for targeted evidence documents. Include
  checkpoint identity, constraints, permissions, progress and tooling.
  Use `brief` for a supplied greenfield
  specification and `guided` for an idea requiring discovery.
- Reconcile the generated requirements, executable task graph, independent
  tests and platform acceptance gates with the full requested milestone before
  approval or delegated launch. Retain unresolved requirements and prerequisites.
- Answer onboarding questions from the conversation and project evidence first.
  Resume with `--continue-onboarding --clarification TEXT`. Ask the user only
  for consequential unresolved intent or authorization. Supply the selected pinned
  runtime and command configuration when available and continue the same workspace.
- `tools/prepare.py project` is the low-level preparation command for an
  already authored complete task contract. It takes its entire scope from
  supplied tasks and checks. Benchmark and demo inputs describe bounded trials.
- For continuous project execution use `serve` or uncapped `resume`, inspect
  the requirements ledger and continue eligible work. Cycle limits are for
  deliberately bounded trials. Stop on user direction, verified completion or
  a concrete all-work blocker. Honor existing stop and reconciliation controls.

When developing Supervisor itself, follow the existing architecture and tests.
Keep the project source, operator-owned contracts, credentials, runtime, and
supervisor state within their respective established boundaries.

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
