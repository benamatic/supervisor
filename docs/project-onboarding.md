# Onboard and execute the complete project

This is the entry point for an operator or AI coding agent instructed to use
Supervisor for a new or existing product. A successful installation supplies
the orchestration system. The onboarding plan defines what it will deliver.
Supervisor can only schedule requirements and tasks represented in its actual
approved project profile.

For a verified profile without dispatch, use `--delegate --prepare-only` with
the normal adoption arguments and pinned runtime. This performs delegated review,
compilation and profile verification. Inspect the result with the agency
`inspect` command. `--plan-only` stops earlier and does not prepare a profile.

## Start with a conversation

If you are already in a project's root directory, clone Supervisor there and tell
your current Codex agent to use Supervisor to complete the project and roadmap.
The agent uses the context it already has and supplies the full milestone to
`tools/onboard.py --mode adopt --objective TEXT --delegate` from that directory.
The default source is the current directory. The initializer automatically
chooses a separate per-project control workspace and excludes the nested
Supervisor checkout from the product files. The generated profile location is
displayed during setup. Existing product files stay in place.

Set up one project folder containing `supervisor/`, the product source in a
separate folder such as `product/`, and the roadmap or other supporting files.
From that folder, run `python -B supervisor/tools/onboard.py` once. This creates
workspace guidance without selecting an onboarding mode. If a Python runtime is
already provisioned, pass `--runtime PATH` to record its location for the agent.

Open Codex in the project folder and describe the desired outcome. For example,
"My existing application is nearly finished. The program and roadmap are here.
Assess the code, plan the complete milestone, and use Supervisor to finish it."
The agent reads `AGENTS.md` and `agency/KICKOFF.md`, locates the product and
existing roadmap, and chooses adoption directly. The user can delegate ordinary
planning and engineering decisions in that request. Ask only when a consequential
choice or missing prerequisite needs operator input.

The current session is the project-context owner. It locates the source and
reads the complete roadmap, issue ledger, checkpoint and relevant handoffs.
For an existing project it runs adoption directly, using the current directory
when that is the product root. A concise `--handoff` document records the
project identity, progress, constraints, permissions and available tooling.
Supply the complete `--spec` and `--acceptance-matrix` when available, with
repeated `--reference` arguments for targeted nonsecret evidence documents.
Use `--source` for a product elsewhere. The source stays in place.

Write a concise nonsecret session handoff with the following fields. Use
absolute paths and mark unknown values explicitly.

| Field | Contents |
| --- | --- |
| Source and identity | Product root and project name |
| Checkpoint | Commit or tree identity, completed work and known failures |
| Objective | Full requested milestone, roadmap paths and acceptance IDs |
| Authority | Allowed local changes, constraints and prohibited actions |
| Tooling | Actual build/test commands, pinned runtime and configured guest providers |
| Evidence | Candidate-specific results and relevant project files |

For example, the source is `C:/Projects/tally` at commit `abc123`. Complete
`README.md` with local changes and tests. The test command is
`C:/Python/python.exe -m unittest discover`. The guest provider is unknown.
Supply the handoff with `--handoff`.
Resolve ordinary technical questions from the session and source first.

The planner retains supplied IDs, exact structured definitions and the full
specification, groups related work into sprints and records genuine dependencies.
An omitted assignment is corrected in the saved draft before approval. For
unavailable live acceptance, a locally testable engineering criterion links to
the original IDs and a separate verification assignment retains their gates. Engineering chooses files and
tests during execution. QA reviews candidate-bound evidence. Missing acceptance
providers remain visible while unrelated eligible engineering proceeds.
Delegated approval binds the compiled plan to the source and authority.
Continue a prepared profile with `--continue-onboarding` or the agency entry
point. Existing pause, stop and reconciliation controls remain in force.

On Windows, the pinned Python directory must permit temporary AppContainer ACL
grants. Prefer a provisioned user-owned installation. Answer consequential
clarifications from existing context first and ask the user when authority
remains unresolved.

The CLI steps below describe what the agent does on the user's behalf and are
also available for manual control.

### Existing files elsewhere on disk

The project folder is the control workspace. Give the agent the actual source
folder and any external roadmap, requirements, or handoff locations. It uses
`--source` with the existing product path and `--spec` or `--acceptance-matrix`
with the selected documents. The source stays in its existing location and
Supervisor creates disposable engineering stages, promoting accepted changes
back to the chosen source. If you ask for an isolated working copy, the agent
can create and verify it before adoption, preserving the original project.

## 1. Establish the requested milestone

Read the user's complete request, including the prior conversation when
continuing work. Find the source, product brief, current milestone and roadmap,
acceptance matrix, open issue ledger, existing tests, candidate-specific evidence
and relevant handoffs. Identify the current checkpoint and previously accepted
behavior. Record the intended delivery boundary, required workloads and timing
budgets, integrations, constraints, permissions and independent evidence needed
for each outcome. Preserve original source and historical evidence when an
isolated working copy is requested.

If a compatible profile already exists, use `status` and `inspect` with that
profile. Verify its checkpoint and requirements against the current request.
Resume existing work or use the [reviewed plan migration workflow](../documentation/architecture.md#onboarding-review)
for an intentional roadmap change. When switching releases, first check profile
compatibility and supported migrations. Keep the old state available for recovery.
For a fresh profile, use the full adoption flow below. Reusing a benchmark's
inputs creates a profile for that benchmark's contract.

## 2. Select the intake workflow

| Client starting point | Entry point |
| --- | --- |
| Existing product, unfinished milestone or incompatible older profile | `tools/onboard.py --mode adopt` |
| New product with a supplied specification | `tools/onboard.py --mode brief` |
| New idea requiring product discovery | `tools/onboard.py --mode guided` |
| Complete, independently reviewed operator-authored task contract and protected tests | `tools/prepare.py project` |
| Disposable proof of the engineering runtime | `tools/prepare.py demo` |

The low-level project preparation command takes its entire objective, task
graph and checks from its arguments. It creates a valid profile even when the
contract represents only one repair. Use the onboarding tool to reconstruct a
project roadmap before preparing a profile.

For an existing project, choose a product source separate from the control
artifacts and Supervisor checkout. A `product/` subfolder of the project workspace
is supported, as is an external source. Supply the full brief and any existing
acceptance matrix explicitly. The brief may contain text from several
authoritative handoffs, including external references and milestone-level gates.
The matrix is JSON, either an array of objects with unique `id` fields or
an object containing that array as `cases` or `requirements`. Each ID must appear verbatim
as a requirement in the plan. For example, include IDs for sustained workloads
and timing budgets as well as individual feature cases when the matrix is the
authoritative acceptance contract. Additional requirements may be inferred from
the brief and source evidence.

```powershell
$Control = 'C:/Projects/my-project'
$Supervisor = "$Control/supervisor"
$Source = "$Control/product"
$Onboard = "$Supervisor/tools/onboard.py"
$Agency = "$Supervisor/supervisor/agency.py"
$Profile = "$Control/agency/profile/project.json"

python -B $Onboard --workspace $Control --mode adopt `
  --source $Source `
  --objective 'Complete the requested product milestone, including its entire acceptance matrix' `
  --spec "$Control/project-milestone.md" `
  --acceptance-matrix "$Source/qa/acceptance.json"
```

Replace the example paths and objective with the actual project evidence. Explicit
intake documents are fingerprinted and retained in full. Very large model views
use fingerprinted local document and requirement references. Automatic
source excerpts prioritize roadmap, acceptance, issue and progress documents, and
are bounded to 1 MiB total and 64 KiB per file. Review the reported truncation and
budget exhaustion. A prose roadmap is enough to start planning when the project
has no structured acceptance matrix. Use a concise authoritative brief and matrix when the wider
source corpus exceeds the excerpt budget. Keep real secrets outside the adopted
source inventory. A conventional `.env.example` remains fingerprinted with the
source and its contents are skipped during intake.

The planner records its mode, objective, source identity and explicit intake
document hashes in `agency/onboarding.json`. It writes `agency/plan.json` with
the product brief, design, roadmap, versioned requirements, task scopes,
dependencies, evidence, deferred verification and adoption provenance. If
planning needs clarification, use `--continue-onboarding --clarification TEXT`.
Resolve any changed input or rejected plan before provisioning.

## 3. Verify that initialization covers the milestone

Review the proposed plan alongside the original request and evidence. The
minimum review includes the following.

1. Every requested acceptance case has a requirement with its original ID.
   Timing, continuous workloads, integration, safety and release gates also
   appear as requirements where the milestone calls for them. The CLI rejects
   missing IDs from an explicitly supplied acceptance matrix, and compilation
   requires every declared requirement to have sprint coverage and a verification disposition.
2. Sprints have meaningful acceptance criteria and genuine dependencies. The
   authorized product root is the default scope. Explicit path restrictions remain in force. Historical
   passes remain evidence about their original candidate until revalidated.
3. Engineering and QA select tests that exercise actual product behavior during execution.
   Native or live acceptance requires the matching independent platform or
   device evidence. Identify all unavailable runners, dependencies, guest
   integrations and permissions before authorizing execution. A code check
   cannot establish that an independent live effect occurred.
4. The executable graph represents the whole approved milestone. Compare the
   printed number of required cases, requirements and tasks with the original
   contract. A separate roadmap Markdown document or open-issue list alone
   does not queue engineering work.

Some existing projects require custom acceptance integrations. Supervisor's
built-in native QA supports documented providers and operations. External test
infrastructure and specialized verification may require an integration or
operator-owned verification procedure. Keep those acceptance
obligations visible and report unavailable verification as a blocker. Verify
that the plan and provider can represent the required effects before launching
full automatic execution. See [native QA operations](native-qa.md).

## 4. Approve and provision

Provision the pinned runtime and offline dependencies. For an existing complex
or mixed-language product, supply a reviewed `commands.json` covering its actual
test and build entry points. A focused command from an earlier repair may be
useful for targeted evidence, while the milestone's regression and final gates
still need their full approved coverage.

Approve the exact reviewed plan hash and prepare it.

```powershell
$Runtime = 'C:/SupervisorTools/python'
$Commands = 'C:/SupervisorWork/project-commands.json'
$Hash = (Get-FileHash "$Control/agency/plan.json" -Algorithm SHA256).Hash.ToLower()
python -B $Onboard --workspace $Control --approve $Hash --runtime $Runtime `
  --commands-file $Commands
```

To delegate ordinary local planning and execution, add `--delegate` in the initial
adoption command when the client has authorized that autonomy. Onboarding uses the
runtime recorded during bootstrap; `--runtime PATH` explicitly selects a different
provisioned runtime. Delegated approval checks source identity, coverage and dependencies before launch. For a delegated
plan awaiting provisioning, use `--continue-onboarding --runtime PATH`. Use
`--plan-only` to stop after delegated approval without launching engineering.

If engineers need external reference directories, configure `reference_roots`
and the appropriate permissions before dispatch. Pin a Git reference with
`reference_revisions`; for an unpinned reference grant the exact needed path in
`codex_read_roots` as well. A reference listed in a packet is not itself a
filesystem permission. Use `--codex-read-root` with direct preparation or edit
the operator-owned prepared profile before launch. Check the actual accessible
reference files and pinned command dependencies. See [architecture](../documentation/architecture.md).

## 5. Execute and monitor the full project

```powershell
python -B $Agency --config $Profile status
python -B $Agency --config $Profile inspect
python -B $Agency --config $Profile serve --poll 15
```

Start this in a foreground terminal with the supported Windows worker environment.
The `inspect` output includes the active objective, approved plan hash, requirement
dispositions and ready task count. A manual contract has an empty approved plan
hash. Compare those fields to the reviewed milestone before dispatch.
For a stopped profile, inspect the control state first and use an explicitly
authorized `serve --resume` or uncapped `resume`. Respect reconciliation gates.
Use `--cycles 1` only for a deliberately bounded trial. The service waits without
model calls when no task is eligible. Monitor the ledger and evidence while
authorized work remains. Resolve recoverable configuration issues and continue
other eligible tasks when a prerequisite is blocked. Stop on user direction,
verified milestone completion or a concrete all-work blocker. Inspect `status`
and `inspect` to distinguish those outcomes and report the full requirement
disposition. An idle process, a successful cycle, or a successful exit alone
cannot establish milestone completion.

## Desktop requirements beyond native actions

When a required desktop behavior needs custom input or observation, the
planner can propose a candidate-bound guest job on a provisioned Windows or
Linux VM. Independent QA can also author a bounded diagnostic job from the
full requirements and project evidence. Jobs can reuse project tests or create
scripts and fixtures, discover guest tools and use an isolated interactive
session when needed. Supervisor executes the reviewed job in the owned guest
and retains observed outputs and attachments. Repeated defects are replayed
through the repair workflow. Permanent acceptance changes require a reviewed
plan revision. See [native QA](native-qa.md#intelligent-guest-testing) for
the job contract and guest prerequisites. Record missing hardware, services,
credentials or permissions as concrete blockers.

Structured acceptance IDs remain authoritative. Scope extraction separates
distinct product outcomes from repeated gates and procedures in one pass.
When a live prerequisite is unavailable, eligible engineering can proceed and
choose appropriate local checks during execution. The original live
acceptance remains blocked until its reviewed gate is available.

The delegated path reuses the recorded runtime or discovers
`SUPERVISOR_RUNTIME` and the current Python installation. It reports pinned
command availability, registered and recipe-bound platforms and outstanding
acceptance IDs. After profile preparation, `--continue-onboarding --plan-only`
can run restricted guest role preflight without launching engineering. Set
`SUPERVISOR_NATIVE_QA_ROOT` to a smoke-checked installation to reuse its
registered providers. The session agent should supply a concise handoff when
the request contains relevant context outside the repository. Clarifications can resume the same intake before approval. Approved plans require a
reviewed revision before their acceptance contract can change.

Candidate validation runs required native checks against the exact candidate
before promotion. Final review reuses and verifies the bound receipts.
Requirements with protected and native checks require evidence from both.
For desktop behaviors requiring custom interaction, QA can author and review
a guest observer using the available guest tools. The node runs it against
the candidate and records the observed output and attachments.

## Reusing prepared infrastructure

Run `tools/native_setup.py install` or `repair` for the required provider in a
dedicated installation root. Select that verified root with
`--native-qa-root` during onboarding. Windows image creation is a separate
one-time Packer operation described in [native QA](../documentation/native-qa.md).
Project onboarding binds approved build contracts to the registered template.
A new project or lease does not rebuild the image. Keep project-specific
toolchain commands and independent acceptance in the approved plan.

For supported existing projects, delegated adoption selects discovered commands
and their working directories automatically. Supply `--commands-file` for a
specific operator-approved configuration. Use `--editable-path` repeatedly to
restrict engineering to particular relative files or directories. A compatible
approved preparation is reusable. Live desktop acceptance becomes a separate
verification assignment after local engineering, so unavailable infrastructure
does not block that initial local sprint.

## Optional restricted execution resources

An operator can provide `project_qa` in the commands file for a dedicated
Windows QA scratch directory, individually hashed host executables and
inventoried offline read roots. See the [configuration reference](../documentation/reference/contracts.md#restricted-execution-resources)
for fields and an example. Preparation checks the declarations. The
independent runner measures availability through AppContainer before work
is dispatched. A stopped profile can use the reviewed execution-resource
binding tool and resume without repeating adoption.

### Inspect or measure onboarding stages

Use the same control workspace for every command.

```powershell
python -B $Onboard --workspace $Control --stage-status
python -B $Onboard --workspace $Control --continue-onboarding --prepare-only --runtime $Runtime
python -B $Onboard --workspace $Control --continue-onboarding --readiness-only
```

The first command reports recorded discovery, provisioning and readiness
checkpoints. The last command runs the restricted local resource probe without
dispatching engineering. Platform and baseline/product acceptance still use
their approved independent checks. Use the existing reviewed resource binding
and recovery procedures when preparation or readiness is blocked.
