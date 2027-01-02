# Supervisor v0.4.10

- **Approve the project once.** Onboarding checks the request for coverage and feasibility, keeps requirement IDs stable through revisions and presents one local execution contract. Supervisor handles runtime discovery and carries the approved scope into planning and implementation.
- **Choose the Engineering team.** The workflow shows the agents for the selected method, including Independent QA when enabled. Editing the team creates a custom profile.
- **Ask QA for feedback during development.** Engineering can request a code review or a focused check. Feedback never substitutes for final acceptance. Supervisor verifies final observations against the approved criteria and candidate.
- **Improve evidence handling.** Command checks distinguish launch instructions from expected output. Browser QA can revise a plan when a disabled control prevents a click. Windows QA checks process exit and the launcher, and can repeat a stalled text read against the same saved image without repeating guest input.

Ten consecutive fresh local projects passed 53 of 53 criteria on the pre-release build after one owner approval per project. The run covered five command-line tools, three offline websites and two Windows applications on QEMU. See [verification scope and known limits](documentation/implementation-status.md#v0410-release-evidence).

## Supervisor v0.4.9

- Windows Sandbox now runs on a private desktop. Recheck Sandbox under Infrastructure after upgrading. A busy Sandbox is left alone and a failed private launch stops without opening a visible client.
- Choose Windows Sandbox or Windows QEMU as the default for new checks. Explicit project policies remain pinned. Independent QA shows a read-only Sandbox preview. Guest images alone cannot approve a project.
- Run the [standalone QA Testing Lab](documentation/qa-testing-lab.md) from the source checkout with either Windows provider. The pre-release hidden Sandbox campaign passed all 50 tasks on one host. All 337 QA screenshots matched live viewer samples. See [evidence and scope](documentation/implementation-status.md).
- The Windows toolkit covers 38 tools on one display. Rebuild the separate lab toolkit from this version before running diagnostics. The installation ZIP excludes development labs and tests.

## Supervisor v0.4.8

- Run the standalone QA Testing Lab from the development checkout. Submit natural-language tasks and watch the disposable Windows QEMU guest. Standard-user UI Automation adds control discovery alongside screenshots.
- The controlled fixture campaign passed 50 of 50 checks on one host before the version update. See the [evidence and limitations](documentation/implementation-status.md).
- Review criteria and verification policy during intake. Engineering proposes a roadmap after approval and Supervisor checks coverage of the original criteria.
- Track separate QA results and missing observations across grouped tests. Existing approvals retain their pinned runtime.

## Supervisor v0.4.7

- Windows QEMU setup now restores a clean Windows image from installation media with DISM. It verifies the guest clock and reuses compatible QCOW2 bases, including existing Packer builds. Prepared VHD and VHDX images can also be imported. Windows Sandbox remains the preferred option for eligible tests.
- Windows verification shares a boot for compatible checks and isolates the deliberate failure test. A stalled TLS handshake no longer blocks the next guest connection.
- On one WHPX host with local Server 2022 Evaluation media, setup reached Ready in 9m 15s from installation media and 4m 40s from a cached QCOW2. These measurements include enrollment and desktop checks and exclude downloads.
- Start a project from a compact composer. Use **+** for options and select **Auto** below the text area. Progress stays visible while the active project is onboarding.
- Choose a native model from the signed-in Codex CLI catalog or enter an ID manually. Connection history displays the tested model, recorded result and any suggested next step.
- Engine settings fit narrow screens. Successful role and connection saves display **Saved** for ten seconds or until refresh. Connection warnings clear when the affected read succeeds.
- The release ZIP excludes test suites and lab assets. Existing approvals retain their pinned runtime.

## Supervisor v0.4.6

- Windows Sandbox is the default for eligible Windows desktop QA after setup. Choose QEMU independently under Infrastructure. Explicit project policies stay pinned.
- Verify Sandbox with a disposable desktop and host-side screen capture. Setup suppresses automatic reboots and shows **Requires restart** when Windows requests one.
- Prepare providers independently, keep successful registrations ready across sessions and use **Manage** for optional rechecks. Advanced now collapses storage paths and groups task history under Events.
- Give owners launch instructions and record eligible manual checks as **OWNER CHECKED** against the delivered candidate.
- Run the separate Sandbox tool lab from the source checkout. All 38 single-screen tools passed five attempts on the tested host. Calculator and Notepad controls used a native fixture. A separate Tk application passed host-observed project QA.
- Includes the coordinator and QA refactoring from 0.4.5. The release ZIP excludes regression tests and lab assets. Existing approvals retain their pinned runtime.

## Supervisor v0.4.5

- Separate coordinator recovery decisions, per-scenario QA execution, protected evidence checks and provider setup into named helpers. The CLI and v2 approval contract remain unchanged.
- Check Python complexity against the installer inventory in CI. The mean must stay at or below 8 and each function at or below 30. See the [development guide](documentation/development.md#complexity-check).
- Refresh the release inventory and recheck enrolled runtime readiness after upgrading. Keep existing approvals and historical evidence with their pinned runtime.

## Supervisor v0.4.4

- Plan up to eight compatible desktop cases together. Check VM readiness before planning, collect separate evidence per criterion and require a second independent observation before routing a desktop defect for repair.
- Run bounded desktop actions locally. Group semantic review and cap optional Assisted QA decisions across the assignment.
- Support an optional pinned Windows toolkit built from the source checkout. The single-screen VM exercise passed 190 of 190 checks across 38 tools without retries. A controlled save defect triggered one scoped repair. Both criteria passed on the corrected candidate.
- Recheck managed VM readiness after upgrading. The release ZIP contains the installer and runtime. The source tag retains regression tests and optional toolkit build tools.

## Changes since v0.4.2

- Plan desktop checks from the observed interface and preserve partial results as gaps. Recheck native failure observations, support field replacement and allow a clean Windows source relaunch in the same overlay. Changed provider code requires fresh verification.
- Replace the final QA script repair path with optional Assisted QA using gpt-6.3-astra. Preserve project choices and the Supervisor repair loop. See the implementation status for trial limits.

- Preserve the Independent QA page position, history list and activity log while live results arrive.
- Run supported Python desktop source directly in a managed Windows QEMU guest during final QA. Preserve package precedence, independent evidence checks and disclosed gaps.
- Show **Connected · check due** when an unchanged registration outlives its successful readiness check. Failed checks and changed images still require attention.

- Add project-specific department prompt editing and restore defaults. Consolidate sprint plans and requirements on Engineering Teams and compact the workspace sidebar and chat.
- Move agent history into Supervisor Chat. Show newest replies first and allow reversible, project-specific clearing without deleting records.
- Separate source references in handoff limitations from actual test receipts. Bind PowerShell parser reports to the matching script and parser invocation.
- Reuse an explicit continuation action and checked outcome files for an incomplete sprint handoff without upgrading readiness.
- Verify staged run and build instructions against the candidate and recheck relative build recipes at delivery.
- Revalidate retained Engineering reports against recorded responses and staged context files. Match reported Python module and inline checks to their own commands.
- Fix Engineering source evidence admission for host-measured hashes and supply Windows Engineering with a read-only standard-library Python runtime when no worker is configured.

- Show the current sprint, assignment and blocker on Supervisor and Engineering Teams. Separate planned work from attempts, expose sprint checks and avoid duplicate project validation on ordinary workspace tab changes.

- Move the QA recovery switch to Independent QA and isolate it by project. Restrict reviewer choices to valid finding transitions, including the first assessment after an owner reply.
- Persist Engine settings, named connections and catalog across managed projects for the current OS account. Explain automatic desktop checks in Infrastructure. Recover missing optional suggestions after a dashboard upgrade.
- Carry per-project Auto mode across planning revisions. Keep permissions closed and final approval manual. Pause repeated decisions and stalled defects with an explanation.
- Give independent reviewers and planners fixed forms for coverage, behavior, prior findings and corrections. Assign finding IDs and scope bindings in Supervisor. Correct malformed forms on the same assessment.
- Detect planning-only contracts before approval. Offer a separate request for a local execution proposal, with fresh review and exact approval.
- Separate Onboarding and Infrastructure from the project picker. Queue fresh onboarding sessions in submission order, keeping one active review. Move Engine under This computer with one row per role and provider connection.
- Generate project-specific questions, recommendations, explanations and alternatives through the onboarding agent. Keep custom answers and continue at milestone 3 with verified source reuse. Sending answers leaves approval and project start separate.
- Preserve prior finding identities when a newly added criterion explains a resolution. Retry an invalid assessment at the same review pass with its saved revision history.
- Use short request-local references in agent messages. Intake reviewers choose supplied criterion IDs. Supervisor binds targets, verifies evidence and retains full hashes for approval and replay.
- Show sprint position, implementation progress, verification and filterable agent exchanges on Supervisor.
- Choose a project below the logo or start a separate workspace. New dashboard and CLI intakes require a project name.
- Accept multiple intake references separated by commas or new lines. Background updates keep unchanged views, open sections and active forms in place.
- Reuse an infrastructure installation across projects on this computer under one OS account. Preserve existing project pins and isolate manual VM access.
- Discover QEMU, Docker and managed golden images. Browse for alternate folders and media. Report missing backing disks before setup.
- Connect and verify an enrolled QEMU desktop without rerunning setup. Recheck the same authorized template on service startup when its proof expires or verification changes. Preserve the last registration when a check fails.
- Guide new Windows installations through the existing Packer workflow with registered Server 2022 evaluation media or an operator ISO. Prepare a Debian XFCE desktop from pinned downloads. Reuse cached inputs and existing registered desktops.
- Keep background dashboard workers, status commands and their Windows console helpers hidden. The file chooser and browser console remain interactive.
- Show inline setup validation, timestamped stages and actionable errors. Wait for owned Chromium workers to exit after shutdown disconnects.

# Supervisor v0.4.2

- Follow Independent QA with live status, selectable runs, a progress bar and timestamped logs. Turn optional QA recovery on or off in Settings and choose a separate model if needed.
- Browse testing providers, setup progress, recent tasks, guest consoles and resource counters in Infrastructure. Guided QEMU setup supports Windows ISO and prepared QCOW2 media. Desktop readiness verifies disposable controls.
- Use browser keyboard and pointer input on manual VMs. Observe QA sessions and request a timed takeover at a visual action boundary. A touched run cannot establish a pass.
- New owner reviews commission Independent QA on the final candidate. Discover compatible resources, generate bounded interaction scripts when needed and fall back to an adaptive guest walkthrough.
- Keep product repairs, smaller tasks and mini-rearchitecture under Supervisor. Restrict Recovery to QA diagnostics, interaction program fixes and bounded reruns.
- Deliver locally with explicit testing gaps after observer failure. Preserve independent evidence, stop on confirmed product failures and retain release gates. Retry outstanding testing without rebuilding unchanged work.
- Keep test projects outside the installation and remove obsolete calculator and native configuration examples.
- See [setup and limitations](documentation/infrastructure-042.md) and [qualification status](documentation/implementation-status.md).

## Onboarding and review changes included from 0.4.1

- A short objective and references can lead to a substantial inferred product. Drafting and independent review use the same verified evidence. Clarification is reserved for consequential choices or authority.
- Reject duplicate matrix IDs, missing requested platforms and incompatible live targets. Direct and service submissions share validation. Retired planning switches are rejected.
- Correct only affected outcomes, track prior decisions and stop stalled reviews within the three-pass ceiling. Keep exact owner approval.
- New reviews specify observable behavior. Independent QA designs checks on the built candidate. Passing measurements also need a fresh QA assessment bound to the exact receipt and every approved obligation. Existing plan formats retain their evidence rules.
- Engineering sees configured testing capabilities. Missing observers leave visible gaps while eligible checks proceed. A staged handoff labels unverified work separately from release-ready delivery.
- Preserve full Git IDs, windowless Windows helpers and dashboard job selection, progress, pass count, elapsed time and stale-status handling.

See [implementation status](documentation/implementation-status.md) for synthetic verification and limits.

# Supervisor v0.4.0

v0.4.0 reorganizes Supervisor around universal conversational intake, exact human approval and a small deterministic sprint coordinator.

- Replace the required legacy plan/compiler sequence with one canonical project contract. Investigate existing source, retain original requirement/criterion identities, support attachments and references, and review an exact SHA-256-bound contract.
- Dispatch one original sprint at a time. Engineering owns technical design and implementation, proportionate research, bounded child work and continuation context. Validated technical ordering changes preserve approved outcomes and authority.
- Package the six-principle Engineering constitution v1.0.0 and explicitly deliver it with a trusted version and content-digest record. Use behavior-first simplification and actionable changed-area feedback where relevant.
- Commission Independent QA on the actual staged candidate using restricted local commands, protected checks and reviewed provider observations. Bind original criterion, target, candidate and observed evidence. Support protected expected effects, negative observations and meaningful quality criteria when approved. Preserve independent acceptance authority.
- Retain the explicit reviewed Windows/Linux native resource selection and exact typed check/criterion mapping through v2 intake, without forcing native execution for ordinary local CLI work.
- Use measured corrective steering, bounded temporary recovery, compatible nonsecret recovery knowledge, cumulative resource observations and exact authenticated operator response for a verified retry of the same operation.
- Supply one final evaluator, delivery record and shared lifecycle/QA/completion projection for the CLI and local operator dashboard. The dashboard supports current v2 state refresh, exact runtime/target selection, actionable bound blocker responses and real cycle evidence links. The core candidate's focused wiring checks did not require a live browser or VM. The dashboard and product provider capabilities are separate.
- Preserve reviewed conversion and compatible pinned v0.3.x execution; eliminate the retired fixture/proposal/autonomous-policy dispatcher, compiled-plan onboarding and obsolete default guest-selection assets.

Local package integrity, deterministic binding and scoped earlier functional demonstrations have been observed. This core release is intended for owner-led manual evaluation. Complex product testing focuses on Windows and Linux VMs; the Docker-dependent D6 trial and broader web/mobile/full-autonomy qualification remain deferred. The separate original snapshot obligations and approved project checkpoints remain preserved. Additional coding engines are v0.5.0 scope. See [implementation status](documentation/implementation-status.md) and [capability status](documentation/public/capabilities.md) for current qualification limits.

# Supervisor v0.3.13

Previous entries retain their historical release and qualification context. The current additional engine integration target is v0.5.0.

- Share continuation decisions across scheduling and status, and retain verified causal failure evidence through reviewed task revisions.
- Execute bounded behavior-first architectural recovery through the existing departmental review and engineering workflow.
- Project independent user acceptance from current release evidence and separate compiler-derived engineering obligations from user scenarios.
- Resume the snapshot project through the reviewed S6-service redesign and S6-desktop implementation. Full snapshot acceptance and native rollback remain pending.

The matched production Python measurement shows aggregate CC rising from 16,950 to 17,245 and cognitive complexity from 18,415 to 18,730. The scheduling and acceptance owners remove duplicate decisions while the additional recovery workflow increases overall code and complexity. The cumulative hotspot review remains open for v0.3.15.

# Supervisor v0.3.12

- Separate engineering completion from independent functional acceptance in reviewed version-3 plans.
- Run independent native acceptance against usable candidates, preserving protected checks and legacy policy behavior.
- Retain original snapshot requirements and platform obligations during reviewed migration.


- Reproduce independently selected candidate failures with constrained direct probes and sealed worker evidence.
- Preserve linked protected-check identity across verified assertion-only plan migrations.
- Add a lease-bound fixed-action native hibernation transport and authenticated receipt checks.
- Support independently reviewed behavior-first redesign after qualifying engineering failures.

The refreshed Windows and Linux registrations passed cold broker health checks.
Product-owned native boot, full disk and volatile-session rollback, final redesign
demonstration and installed release verification remain pending.

- Preserve exact prior candidate work and offer sealed historical direct probes for fresh independent execution.
- Schedule eligible engineering ahead of standalone equal-priority regression rechecks.
- Validate pinned recovery media and complete logical targets, and bind stopped-source observations to the exact owned native lease.
- Coordinate reviewed recovery phases with durable ownership and fail-closed checks.
- Bind private read-only key media and bounded system writes to approved native recovery.
- Complete retained independent audits during reconciliation and scope missing-criterion corrections to their bound evidence.
- Restrict reviewed Codex read grants to pinned toolchains and inventoried briefs.

Neutral Windows and Linux dynamic interactive fixtures and same-machine hibernation feasibility have passed on the recorded owned configurations. Product-owned boot, independently observed full disk/session rollback, and complete snapshot delivery remain pending.

# Supervisor v0.3.11

- Bind retained validation to the restored candidate and replay linked repairs within the previously admitted parent scope. Restore parent changes before applying a retained repair.
- Route independently identified evidence gaps on a revalidated task back to scoped engineering. Preserve the independent acceptance gate.
- Bind literal unittest selections to inventoried candidate tests and a recognized test runner.
- Retain verified candidate work as a seed for fresh evidence repair. Reconcile only exact trusted generated pytest probe grants. Schedule eligible new work using unchanged accepted dependency contracts while retaining the regression floor.
- Share canonical path and KPI filter validation across their callers.
- Preserve browser setup during component preparation.
- Consolidate trusted observations and reuse compatible readiness and QA evidence. Keep candidate, scope, and receipt checks in force.

The scoped compact acceptance fixture exercised ordinary and protected checks with an automatically recovered isolated-check timeout. This scope does not establish full native snapshot or recovery acceptance. Windows and Linux full-session hibernation feasibility was observed on compatible owned machines. Neutral Windows and Linux dynamic interactive fixtures passed, including negative controls. Product-owned recovery boot, full snapshot native acceptance and complete project delivery remain pending.

See the accompanying source and installation manifests for exact release identities and checksums. Codex is the verified engine. Additional live engines remain deferred to v0.4.0.

# Supervisor v0.3.10

- Route engineering, deterministic checks, native verification, independent review and promotion through explicit phases.
- Record task-scoped prerequisite dispositions and validate reviewed operation budgets.
- Support reviewed remaining-task splits with unchanged requirement coverage.
- Retain compatible local evidence across reviewed native-only bindings and expose native lease timing.
- Add conservative ordinary command selection contracts and exact-candidate receipt reuse.

A neutral VM-management project completed through delegated Codex engineering and independent QA on Linux QEMU with TCG. The reviewed native-only rebind retained compatible local proof. The corrected continuation launched no fresh local workers. An earlier continuation launched one unnecessary worker before the correction.

The central route and dashboard projection hotspots were reduced. The closure pass subsequently reduced the count of functions above complexity 30 from 94 to 92 while total production lines and aggregate complexity increased. Further simplification remains open. Other live engines remain deferred to v0.4.0.

# Supervisor v0.3.9 development checkpoint

The three-stage onboarding milestone remains under verification.

- Local observation budgets include cleanup allowance and record command and teardown timing.
- Worker reconciliation resolves the owning plan from the scratch allocation.
- Incomplete baselines and unknown configuration identity no longer establish readiness.
- Scoped engineering dispositions and bounded pytest source hints support independent review.
- Native selection supports approved typed jobs and compact structured Codex selection.

Focused Windows worker, pytest and local receipt reuse checks passed. A standalone
Codex selector returned a terminal result. Current integrated native acceptance,
full structured handoff and final release gates remain open. Codex is the
verified engine scope. Additional live engine and provider acceptance is
reserved for v0.4.0.

## Supervisor v0.3.0 local candidate (historical)

- Unified Windows-hosted local service with Onboarding, Supervisor, Engineering Teams, Independent QA, Infrastructure, KPIs and Settings.
- Governed existing-project adoption, restricted execution resource readiness and reviewed binding, candidate-bound independent pytest evidence, historical QA-only recovery and explicit proof ancestry.
- Corrected mixed local/native engineering-stage binding and evidence-bound review identity for large QA packets. Baseline and candidate file-preservation evidence is bound alongside independently measured behavior. Retained checks remain subject to compatible candidate, worker, plan and artifact identities.
- Versioned source installation and update with public documentation, both resource-binding entry points, operator native smoke utilities and deterministic installation inventory.
- Current release-owned Windows and Linux restricted build and independent visual acceptance, negative controls, released leases, compatible Windows image rollback and refreshed scheduled-account failure diagnostics. Guest selection resolves the independently bound enrolled application identity or surfaces its missing executable metadata before dispatch.
- Codex is the verified execution engine. Alternate native adapters and provider routes are experimental and unverified in the approved release scope. Named connections require authorized native-account access.
- Windows and Linux native targets require compatible, independently verified managed resources. Mobile QA remains experimental.

See [capability status](documentation/public/capabilities.md) and [implementation status](documentation/implementation-status.md) for support and remaining verification. The accompanying source manifest identifies the exact candidate commit, file hashes, archive hash and content-addressed installation identity.
## v0.3.10 acceptance closure

- Bound safe read-only QA timeout continuation to the original task deadline and retained candidate identity.
- Validate ordinary command reuse against reviewed closed dependency inputs and original worker evidence. Reuse identical structured assertions when the full criterion is independently assessed.
- Share native observations only for identical approved jobs and verified current receipts. Distinct dynamic and declared jobs remain separate.
- Report fresh and retained check effort separately. Legacy receipts without unique worker identity remain unknown.

Local acceptance and platform limits are recorded in implementation status. Codex remains the verified engine; other live engines remain deferred to v0.4.0.

### Release compatibility

The release also keeps explicitly compiled legacy plans migratable while verifying any bound intake references, bounds optional independent-review excerpts for older profiles, and aligns the deterministic engineering test double with current requirement dispositions. Synchronous QA revalidates the delivered candidate when the final reviewer identity changes.

### Local acceptance limits

The focused ordinary and scheduler proofs cover changed-candidate selection, full final checks, bounded staged QA continuation and reviewed task splitting. Automatic continuation currently requires a verified staged candidate and a safely stopped read-only QA operation. Exact structured pytest cases can satisfy compatible scoped observations without another worker. Final review can request one fresh judgment for missing citations to valid bound evidence.

The count of production functions above cyclomatic complexity 30 decreased from 94 to 92 against the starting checkpoint. Total production lines and aggregate complexity increased. Windows live dynamic acceptance and further aggregate simplification remain open. This release includes the observed local acceptance scope. Current Windows dynamic acceptance, broader safe build/test/guest continuation and further aggregate simplification remain follow-up work.
