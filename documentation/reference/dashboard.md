# Dashboard and HTTP API

## Supervisor prompt editor

On Supervisor, select the department and function, edit the prompt, and choose Save prompt. Restore default removes just that override. Each approved project stores its own settings. Stale saves are rejected. Changes apply when the updated coordinator next prepares that function. Active calls keep their original prompt. Keep secrets out of the editor. The selected engine receives the prompt and the run records retain it.

The editor covers sprint Engineering, Independent QA, Assisted QA troubleshooting and available recovery functions. Machine-wide onboarding, the approved contract, runtime instructions, schema validation and Supervisor’s repair policy stay separate. Engineering Teams holds the sprint plan and full requirements list.

## Engineering workflow

Choose **Methodology** to load a complete Engineering team. Each preset supplies the actual ordered roles, responsibilities and method instructions. The [method guide](agents.md#method-templates) explains the choices. The preview counts sequential Engineering roles. Independent QA appears separately at feedback and final verification when enabled. The adopted workflow shows the feedback units from the current plan.

Use **Edit agent** to change a role or responsibility. Choose research, advice or review and select **Add agent** to insert an optional role in phase order. **Remove agent** deletes an optional role. One planner and one builder are required. Redirect incoming branches before deleting a destination. The first edit marks a changed team **Custom**. Choosing a preset loads its original team. **Undo** restores the previous draft. **Save workflow** updates the local team for future plans. Existing plans keep their adopted roles.

The saved instructions guide Engineering during planning and implementation. Supervisor retains dispatch, evidence checks and independent QA. Modes do not add tools, schedule meetings or authorize deployment.

Use **Engineering Teams** to chat with Supervisor about roles, responsibilities, methodology and decisions. Try “Have an analyst flag high-risk changes. Ask an architect for advice only when the analyst flags a risk. Have a reviewer send defects back to Engineering, up to twice.”

With QA enabled, the preview shows when independent QA runs. Agile, Iterative, Scrum, Spiral and XP check each increment. Other methods check units marked for feedback. Engineering can also request feedback during work. The Independent QA history distinguishes a code review or focused check from final acceptance. Owner decisions remain yours.

**Send** requests a read-only draft from the Engineering model with the current preview, message and recent conversation. No project source is attached. Leave credentials and private material out of the conversation. Starter suggestions only fill the composer. Review the preview and its Yes and No destinations, ask for changes, undo a revision or discard the draft. **Save workflow** applies the preview to future plans on this computer. The conversation is a tab draft and a reload can clear it. **Engine** manages model selection and connections separately.

The current project section shows the adopted workflow, approved criteria and roadmap when available. At the review limit, **Engineering Teams** and **Supervisor** show the finding and the two candidate-specific actions. See [Engineering workflow](agents.md#engineering-workflow).

## Sprint progress and agent chat

Supervisor and Engineering Teams share project, cycle, sprint and assignment status. A blocked assignment shows the recorded reason and time. An approved plan can have zero accepted sprints. Engineering Teams lists current outcomes, expandable acceptance checks and the ordered sprint plan. An upcoming sprint does not represent an attempt. A blocked request can appear without an accepted reply.

During sprint work, tabs share an in-flight snapshot read. Final acceptance, delivery and owner requests still retrieve live status. A cold read after a state change may take longer. Startup reconnects from saved infrastructure settings. Desktop checks run on request.

Supervisor shows the current or next sprint, its goal, the active department, repairs, accepted sprints, implemented outcomes and independently verified criteria. Final acceptance and delivery gaps remain visible separately. Open Supervisor Chat above Supervisor to filter exchanges by agent and sprint, newest first. Clear empties the screen for this tab only. New replies remain visible. Show full history restores cleared exchanges and loads older recorded cycles on demand. No clearing preference is saved. It shows excerpts from the intake and review, then recorded assignment instructions and receipt-matched reply summaries for up to 200 recent cycles. Draft and rejected messages are informational. Raw prompts and tool transcripts stay out of the feed.

## Projects and shared infrastructure in 0.4.4

**This computer** contains Onboarding and Infrastructure. Both are shared across workspaces for the current OS account. **Workspace** contains the project picker and project operations. **Engine** also appears under This computer. Each role fits on one row in wide panels. Narrow panels group labeled fields below or beside the role. Select a role name or its checkbox to override the default. Clear it to inherit the default again. For the default Codex profile, **Native model ID** lists visible models reported by the signed-in CLI. Choose **Enter another ID** to type a custom value. Named connections and unavailable catalogs keep manual entry. Supervisor caches the list for 30 minutes. Discovery sends no model prompt. **Test saved role** sends one native request after confirmation. Check history shows the model, job state and any remediation. Saving roles or named connections shows **Saved** for ten seconds, until manual refresh or until you leave the page. Background connection warnings clear when the affected read succeeds. If a save cannot be confirmed, check the saved settings before retrying. Engine selections, connections and the model catalog persist for every managed workspace under the same OS account. Project QA machines, observations and lease controls stay with Independent QA.

In **Onboarding**, the **Start a new project** composer appears above the progress card when the queue is empty. Type a project name and an objective. Open **+** for a local root or GitHub URL, application target, references and supporting files. **Escape** closes the options and retains your choices. **Shift+Enter** adds a line to the objective. Submit with **Enter** or **↑** to request a review.

After **Approve and Start Project**, stay on Onboarding. The approving tab follows that specific job and opens the approved workspace on **Supervisor** when it succeeds. Waiting reviews remain available under Onboarding. Changing pages or choosing another workspace cancels automatic navigation. Unsaved edits require confirmation before switching. If you reload or close the tab, use the workspace picker to reopen the project.

While an intake is active, the composer disappears and progress moves to the top. The queue shows the current task and any waiting submissions in order. Each submission gets a fresh control folder, uploads, conversation, investigation, draft and review history. A local source path you explicitly supply still refers to that source. Answering a question continues only that intake. A waiting task starts after the current one is approved and the worker exits. You can set a failed task aside while retaining its records. If an approval worker stops before issuing a receipt, wait for reconciliation. **Set failed task aside** becomes available for the same unapproved review once the job is inactive. The server verifies the head of the queue, latest job, intake and requested fingerprint again before advancing. No approval is granted or replayed.

**Independent QA** starts checked for new dashboard projects. Keep it selected to require independent verification. Check the testing policy in the review. Leaving it off skips independent feedback checks and final QA. The local build remains unverified and ineligible for release. Assisted QA helps an enabled check recover and cannot change this policy.

**Auto mode** starts unchecked for each project. Enable it when submitting or on the queue entry. It applies recommended planning preferences across revisions. The service continues when the tab closes. Turn Auto mode off to answer future questions manually. Consent and unclassified questions keep restricted actions disabled. Supervisor retains future acceptance obligations and shows its proposed answers at final review. It pauses on repeated questions, exhausted correction limits or unavailable evidence. Only an authenticated owner can approve the exact reviewed plan.

Submit the request once. Review the objective, deliverable, scope and QA setting on the summary. Expand the outcomes or open the exact contract as needed. **Approve and Start Project** is the one owner action that starts the reviewed local workflow. Planning, building and QA proceed within that approval.

A **Planning only** draft excludes local execution. **Request local execution plan** proposes a new review with the same behavior and restrictions except for the requested local work. Inspect the new review before selecting **Approve and Start Project**.

The picker lists local control anchors by project name. An older project can use the control folder name. Only the selected service handles its project operations. A switch opens a local operator session and does not resume Engineering. See [Infrastructure](../infrastructure-042.md#shared-infrastructure-in-044) for resource selection and readiness.

## 0.4.4

The Infrastructure inventory uses typed setup, installation and health jobs. Browser-only POST `/api/console` uses the existing same-origin session and CSRF checks. Console input and frames bypass the persistent command journal. QA input requires an acknowledged takeover. Supervisor can retry eligible blocked final checks. See [Infrastructure and final testing](../infrastructure-042.md).

## Current v2 boundary

Supervisor's browser dashboard is a local operator interface to the same deterministic project workflow that the CLI uses. It requires the local Python service and a browser. There is no Docker dependency for the dashboard.

Onboarding counts five stages. Supervisor accepts the intake, gathers context, drafts the contract, makes a checked review available and records approval. Clarification pauses progress before review. A stopped job shows the recorded reason. The bar measures workflow stages, independent of elapsed time and project delivery. Windows background workers use a windowless console for command-line helpers.

When independent testing is incomplete, the release panel can show an unverified sprint handoff with its staged location and outstanding targets. The release stays pending.

When the dashboard says **Your answers are needed**, open the contract review or read the individual decisions below it. The onboarding agent proposes a recommended answer, a reason and alternatives for each decision. Select an option or write a custom answer. For older plans or an unavailable suggestion, use **Ask the onboarding agent for options** to generate choices for the saved review. Expand **Why this came up** for the original wording of a summarized question. Use **Send answers for review** to request an updated contract. The dashboard stays at milestone 3 while answers are applied and reviewed. Recommendations grant no permissions. Project approval and start remain separate.

The onboarding timer starts when the latest submission, review retry, clarification or approval job is created. It survives page refreshes and stops at the recorded finish time. During checks, the dashboard distinguishes independent review passes from revisions and shows the time since the last step change. A running clock measures elapsed time only. If dashboard or service observations fall more than 45 seconds behind, the display falls back to the last confirmed duration until updates resume. Editing a form keeps the progress panel live and preserves the draft.

```powershell
python -B tools/supervisor.py serve --workspace CONTROL
```

The printed **Operator dashboard** link is private, expires after ten minutes, and is single-use. Request another with `python -B tools/supervisor.py operator-link --workspace CONTROL`. The foreground service can be stopped with Ctrl+C. The service anchor identifies the existing intake and profile; it is independent of the product source location.

## Views and ownership

| View | Current purpose |
| --- | --- |
| Onboarding | Conversational objective, optional local repository or GitHub source, nonsecret context and attachments, exact current review, correction and explicit approval. |
| Supervisor | Current sprint and criteria, active operation, blockers, release-readiness reason, completion and delivery details, lifecycle controls. |
| Engineering Teams | Conversational workflow design, branching preview, review decisions, scoped sprint progress and recorded assignment evidence. |
| Independent QA | Testing policy, live status and run history for enabled projects. |
| Infrastructure | [Set up providers](../infrastructure-042.md#quick-setup), check readiness and manage VM consoles. |
| KPIs | Recorded usage and metric observations where the relevant projection exists. |
| Engine | Nonsecret default and departmental Codex engine selection, named connection and configuration. |

All admission and progress decisions reside in the trusted coordinator. The shared v2 status and release projection is [completion.project_status](../../supervisor/completion.py). The state retains original sprint and criterion identity, effective current evidence, blocker and active operation. The UI uses the current projection instead of inferring delivery from historical accepted task counts. Evidence summaries and cycle identifiers must match retained records. Missing historical or v2 KPI measurements remain unavailable; no inferred resource totals.

The core manual-test candidate exposes an optional requested application target on intake and an authorized reviewed runtime-profile path on the exact approval panel. Current blocker requests and bounded nonsecret responses are available from Onboarding and Supervisor. The v2 snapshot reader uses the state file signature to detect changes, and timeline evidence links resolve to real recorded cycle IDs where available. These targeted seams received focused source and deterministic checks during candidate preparation. A complete live-browser dashboard evaluation and owner manual application runs remain pending. The same authorized input can be supplied using the [common CLI](cli.md). See the [implementation status](../implementation-status.md).

## Routes

| Route | Purpose |
| --- | --- |
| GET `/` | Operator browser shell. |
| GET `/api/session` | Current operator session and CSRF information. |
| GET `/api/status`, `/api/snapshot` | Current coordinator, intake and project projections. |
| GET `/api/intake-review?intake_id=ID&sha256=HASH` | Exact human-readable review for the named intake and digest. |
| GET `/api/history?offset=0&limit=50`, `/api/evidence/ID` | Available history and retained evidence summary, keyed by recorded cycle ID. |
| GET `/api/kpis` | Recorded metric cohort projection, if available. |
| GET `/api/settings`, `/api/catalog`, `/api/connections` | Nonsecret engine settings, catalog and connection-test history. |
| GET `/api/infrastructure`, `/api/agency-leases` | Existing native registrations, readiness and owned leases. |
| POST `/api/intake-attachment` | Bounded operator file upload. |
| POST `/api/control` | Authenticated operator action. |
| POST `/control` | Bearer-authenticated local machine control. |

Browser mutations require a valid operator session, matching loopback Origin and `X-Supervisor-CSRF`. Send an object containing `action`, `data` and a unique 32-character lowercase hexadecimal `request_id`. Reuse a request ID only for a retry of the identical request. Use the exact current digest for `approve` and the current review digest for a `clarify` correction. Stale revisions are rejected. Machine clients use the restricted service endpoint file in the canonical control directory. Keep its bearer token private.

The [QA monitor](../infrastructure-042.md#watching-independent-qa) reads `/api/qa-runs` with an optional `run` cycle ID. It lists up to 50 QA assignments among the latest 200 cycles for the current approval. The selected run shows up to 300 recent events from bounded telemetry and the admitted result. Planning events identify the group and criterion IDs. A validation correction or rejection occurs before any check runs. Checks that could not start appear as untested. Attempts with insufficient evidence appear as blocked. Raw agent output stays out of this view. The revision-checked `qa-recovery` action updates the Assisted QA project switch on Independent QA. Each project keeps its own choice independently of the shared model selection.

Ordinary approved actions include `submit`, `clarify`, `approve`, `job`, `pause`, `resume`, `stop`, `release-check`, eligible `qa-request` and exact `resolve-blocker`. The latter receives the precise response object described in [command reference](cli.md#exact-blocker-responses). Submitting an operator response cannot itself manufacture readiness or acceptance.

## Implementation

- [service_web.py](../../supervisor/service_web.py) routes browser actions and read-only projections.
- [local_service.py](../../supervisor/local_service.py) owns service discovery, jobs, authenticated lifecycle dispatch and approvals.
- [dashboard_data.py](../../supervisor/dashboard_data.py) produces bounded read-only snapshots, retained evidence and metrics. [completion.py](../../supervisor/completion.py) owns the actual project verdict.
- [dashboard_static/operations.html](../../supervisor/dashboard_static/operations.html) and [app.js](../../supervisor/dashboard_static/app.js) are the operator presentation.
- [engine_settings.py](../../supervisor/engine_settings.py) verifies persisted settings and revisions.

Older stage projections, compiled-plan approval and historical QA-policy screens are available in the pinned [v0.3.13 reference](https://github.com/benamatic/supervisor/blob/v0.3.13/documentation/reference/dashboard.md). The current dashboard works with v2 approval and does not implicitly migrate a legacy profile.

## Following a QA run

Open QA to see which criteria were attempted and why a check could not run. A blocked check can indicate missing infrastructure, an invalid plan or insufficient evidence. Review the activity before sending a product defect to Engineering.

Active desktop previews use the current project’s leases. The static browser preview is read-only. Short checks can finish between refreshes. A released lease has no live frame.
