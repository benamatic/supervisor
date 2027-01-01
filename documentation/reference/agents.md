# Agents and prompts

## Engineering workflow

Open **Engineering Teams** to choose a method, edit agents directly or describe a workflow to Supervisor. The default Engineer plans once and builds each assigned unit. Each step uses a fresh context and the model selected for Engineering on **Engine**. Additional roles use extra calls within the department time budget.

### Method templates

The [catalog](../../supervisor/engineering_methods.py) supplies the picker and the planning agent. Counts reflect Supervisor design choices for a sequential local workflow. Independent QA is a separate department. When enabled it may review staged work on request, and it must verify the final candidate. A scheduled feedback checkpoint also runs before promotion.

| Method | Engineering roles in order | Scheduled feedback |
| --- | --- | --- |
| Default | Engineer plans, then Engineer builds | Marked units |
| [Agile](https://agilemanifesto.org/principles.html) | Feature planner, increment developer | Each increment |
| [Waterfall](https://www.ibm.com/think/topics/agile-vs-waterfall) | Systems architect, implementation engineer, integration reviewer | Marked units |
| [Iterative](https://www.ibm.com/think/topics/sdlc) | Iteration planner, developer, regression reviewer | Each iteration |
| [Scrum](https://scrumguides.org/scrum-guide.html) | Backlog planner, sprint facilitator, developer | Each sprint |
| [Kanban](https://kanbanguides.org/the-kanban-guide/2025.5/pdf/kanban-guide.v2025.5.en.pdf) | Flow planner, developer | Marked units |
| [Lean](https://www.lean.org/lexicon-terms/lean-thinking-and-practice/) | Value stream planner, delivery engineer | Marked units |
| [Spiral](https://resources.sei.cmu.edu/asset_files/specialreport/2000_003_001_13655.pdf) | Risk analyst, cycle planner, prototype engineer, risk reviewer | Each cycle |
| [V-Model](https://ops.fhwa.dot.gov/seits/sections/section3/3_3_1.html) | Systems designer, verification designer, implementation engineer, traceability reviewer | Marked units |
| [Extreme Programming](https://agilealliance.org/glossary/xp/) | Story planner, test designer, driver, navigator | Each story |
| [DevOps](https://aws.amazon.com/devops/what-is-devops/) | Delivery planner, build engineer, operations reviewer | Marked units |

The Scrum backlog planner works inside the owner's approved scope. XP uses sequential implementation and review. DevOps stays local. A customized team retains its base method's guidance and feedback schedule when roles change.

### Routing and permissions

The [workflow](../../supervisor/schemas/engineering_team.json) runs serially. Optional researchers advise one planner. Optional advisers help one builder before each implementation assignment. Only the builder can edit the stage. Reviewers can inspect a ready candidate before handoff. Independent QA and eligible explicit owner checks remain the sources of acceptance evidence.

Read-only roles can answer a yes/no question from their assignment and observations. Supervisor takes the configured branch to the next step, a later role in that phase or the phase exit. A reviewer can also return work to the build cycle. After the configured one to five automatic revisions, a further change request pauses before promotion. The operator can authorize one more revision or hand the candidate to Supervisor under the existing approval. The decision is bound to the specific request and candidate. Resume alone cannot clear it. Earlier linear configurations retain their single follow-up behavior.

Shared settings store `engineering-team.json` separately from model presets. A workflow draft cannot grant permissions or change a contract. Supervisor snapshots the saved workflow at plan adoption. New plans pick up later changes. Existing projects retain their method and can revise order or dependencies within their adopted work.

## 0.4.4

Only Supervisor steers repairs, splits and redesign. The independent Recovery role is eligible only for QA operations. It can supply constrained replacement interaction code to a final QA assignment. It cannot change product behavior, assertions, acceptance or delivery. See [Infrastructure and final testing](../infrastructure-042.md).

## Current v2 boundary

Supervisor owns deterministic project and evidence decisions; bounded departmental invocations supply reasoning and measured reports within their assigned scopes. The five presets are onboarding, investigation, engineering, qa and recovery. Codex is the current execution engine. Additional engines remain future v0.5.0 work. Preset overrides apply to subsequent invocations. Old area overrides migrate where consistent; conflicts use the default and are reported.

For approved projects, the planner, builder and independent QA receive the same verified owner request and corrections. The host supplies a fresh `tool_readiness` view for each assignment. QA also receives the approved delivery and constraints alongside the reported candidate. The assigned criteria define acceptance. The owner request helps QA choose realistic checks without introducing extra requirements.

| Department | Current invocation contract and responsibility |
| --- | --- |
| Onboarding | [project_intake._propose](../../supervisor/project_intake.py) uses the canonical [project contract](../../supervisor/schemas/project_contract_v2.json) and measured context. It creates or revises the review and asks consequential questions. Every new verification-required proposal receives independent feasibility and coverage review. Exact approval is the operator's decision. |
| Investigation | [project_intake.investigate](../../supervisor/project_intake.py) receives a source/focus and returns [intake_investigation](../../supervisor/schemas/intake_investigation.json) for read-only source investigation. Compatible observed source/attachment identity can reuse knowledge. |
| Engineering | [engineering.txt](../../supervisor/templates/engineering.txt), [engineering_assignment](../../supervisor/schemas/engineering_assignment.json) and [engineering_result](../../supervisor/schemas/engineering_result.json). Plan after approval, implement the assigned criteria, choose internal technical approach, verify locally and report actual progress/candidate. The host measures stage identity. |
| Independent QA | [functional_qa.txt](../../supervisor/templates/functional_qa.txt), [functional_qa_assignment](../../supervisor/schemas/functional_qa_assignment.json), [qa_observation_request](../../supervisor/schemas/qa_observation_request.json) and [functional_qa_result](../../supervisor/schemas/functional_qa_result.json). Select sufficient scoped independent observation; the host executes and admits verified receipts. |
| Temporary Recovery | [blocker_recovery.txt](../../supervisor/templates/blocker_recovery.txt), [blocker_recovery_assignment](../../supervisor/schemas/blocker_recovery_assignment.json) and [blocker_recovery_result](../../supervisor/schemas/blocker_recovery_result.json). Investigate a specific actual block, perform permitted diagnostic/corrective actions, report readiness or an actionable operator request. |

### Engineering constitution and autonomy

The canonical [engineering constitution](../../supervisor/templates/engineering_constitution.md) version 1.0.0 contains six principles about required functionality, necessary complexity, focused responsibility, local reasoning, reuse and coherent evolution. Each Engineering invocation receives its exact text from the trusted runtime and the invocation receipt records its SHA-256. These are guiding principles rather than additional approval phases.

Ordinary work can implement directly. Complex work can use research, design, internal review and scoped child tasks when useful. Engineering reports candidate readiness, progress, verified failures, blocks, a split proposal, continuation context and optional technical ordering proposal. The coordinator admits only the exact scoped original work. No agent can change approved outcomes or targets, authority, protected checks or acceptance evidence. A verified latest continuation handoff is granted as an individual read root.

Steering remains in [sprint_steering](../../supervisor/sprint_steering.py). Its measured inputs can request safe checkpoint, split and behavior-first redesign for the original sprint. Independent QA admits exact current observation evidence; the deterministic final evaluator belongs to the coordinator. Recovery can act only on the actual blocked operation within allowed capabilities. Its diagnosis is not product acceptance.

The host configures invocation, capture and scope in [sprint_runtime](../../supervisor/sprint_runtime.py), [codex_access](../../supervisor/codex_access.py), [engine_settings](../../supervisor/engine_settings.py) and [runner](../../supervisor/runner.py). See [contracts](contracts.md) and [execution](execution.md).

## Historical v0.3.x reference

The material below describes the pinned v0.3.x workflow and historical evidence. Use that compatible release for legacy execution.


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
| `oversight_qa.txt` | Historical role, retired in v0.4.0. Final completion uses the current evidence-bound completion path. |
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
