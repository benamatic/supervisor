# Agents and prompts

Supervisor invokes fresh Codex contexts for bounded phases. `codex_access.command` builds the CLI and permission profile. `agency.invoke` selects a template and output schema, captures JSONL events and validates the result. The host records observed thread identities and rejects unsafe reuse. Model settings are resolved per invocation.

## Phase responsibilities

| Template in `supervisor/templates/` | Input and result |
| --- | --- |
| `plan.txt` | Bounded task packet and goals; select an offered task and hypothesis. |
| `research.txt` | Task and reference evidence; return cited local observations and recommendation. |
| `review.txt` | Investigate source and failed hypotheses; return structured findings. |
| `synthesize.txt` | Evaluate research and findings; choose repair, verify, defer or a reviewed redesign. |
| `integration.txt` | Implement scoped missing behavior in a stage. Return changes, checks and hypothesis. |
| `break-fix.txt` | Reproduce and repair a scoped defect. Return changed paths and diagnostics. |
| `repair.txt` | Repair only supplied findings and preserve a regression check when applicable. |
| `preflight.txt` | Review actual diff, scope, safety and ownership before candidate validation. |
| `integrate.txt` | Review whether the staged change may enter candidate validation. |
| `qa.txt` | Inspect candidate and recorded checks against criteria. |
| `routed_qa.txt` | Review routed candidate, protected assertions and evidence. |
| `verify.txt` | Review repair, exact candidate and validation evidence. |
| `close.txt` | Final evidence-bound coordinator review. |
| `oversight_qa.txt` | Review immutable checkpoint, approved criteria and proof. Final review supplies per-criterion coverage. |
| `policy_propose.txt` | Propose bounded data-setting changes using recorded failure evidence. |
| `policy_critic.txt` | Independently assess a policy proposal and its evidence. |

Each response shape is defined by the corresponding schema or caller. Templates and schemas are operator-controlled inputs. A valid JSON response still needs host-side checks. See [schema fields](schema-fields.md) and [module interfaces](modules.md).

## Intake and planning

Intake uses `adoption.codex_request` with a temporary context file and a fresh read-only Codex invocation. `onboarding_plan` defines scope, supplement and judgment schemas. Supplied matrix IDs are retained directly. Judgment requests bind the response to requested IDs and include bounded evidence. References can be loaded on demand and checked against inventory hashes.

The planner assembles the existing plan and protected checks. A separate review evaluates scope and assertions. Identified failures can receive targeted revisions. The delegated approval record binds the resulting plan hash, source identity, objective and authority. Intake and planning are orchestration responsibilities, with model calls where judgment is needed.

## QA and policy

QA receives candidate identity, criteria and evidence. Native checks and diagnostic proposals are bounded by the approved contract and available provider. The coordinator verifies measured results and admits only reproduced, scoped findings. Final QA uses the complete criterion index. Policy proposals have a separate critic and deterministic comparison; live activation is disabled by default.

## Scoped research

Research uses the read-only role sandbox and may inspect files in the supplied
stage and authorized references. Cite existing paths with observations,
separating hypotheses from facts. The coordinator records file hashes and
rejects missing, duplicate or unlisted external citations. Return an
unresolved recommendation with no sources when authorized evidence is
unavailable. Reviewed repair context travels through task evidence and the
candidate-bound prior research, investigation and citation records. Generic
engineering templates remain project independent.

### Bounded local observation review

The routed QA packet includes outstanding IDs, pinned Python executable and mapped
criterion proofs. Use explicit pytest file or node selectors, optionally with
quiet or verbose output and disabled cache. Request grouped assertions for a
compound local criterion. The coordinator executes them inside the approved worker.
The measured-review packet requires a complete independent assessment with exact
plan and result citations. Keep incomplete or native-dependent criteria blocked.

Large QA packets expose both the external packet-file hash and the evidence identity. The output schema pins the expected evidence identity when provided, and the coordinator still verifies exact binding. Derived local criteria retain their distinct independently measured assertions; pending original native requirements retain separate acceptance gates.

Guest-selection action unions are validated against their required fields and operations. An invalid structured response or guest job can receive one bounded correction using the same live candidate report and original requirement, with the rejected response retained. An invalid or absent observation cannot establish product acceptance.

A final review receives host-verified excerpts of its exact indexed proof
files, with requirement IDs, proof aliases, source hashes and availability
dispositions. A manual request at a blocked final-review boundary is
scheduled as a reviewed final attempt under the existing governance budget.

## Behavior-first redesign

After repeated verified behavioral failures, research and review reconstruct the
required and observed contract. Synthesis can propose a bounded design with
requirement-to-proof traceability, scope, dependencies, migration and failure
constraints. Independent design review binds the proposal to the source, task,
requirements and evidence. Earlier redesign requires a source-bound structural
finding. Infrastructure and test-harness failures retain their own recovery
paths. The assigned engineer receives the reviewed design through normal staging
and QA checks the delivered change and original acceptance. Changed bindings
require review again. Existing task budgets and stop controls still apply.
