# Dashboard and HTTP API

Start `python -B supervisor/tools/supervisor.py serve` in the product folder.
Open the printed **Operator dashboard** link. It expires after ten minutes
and can be used once. Run `python -B supervisor/tools/supervisor.py operator-link`
to request another link from the running service. Keep these links private.
Stop the foreground service with Ctrl+C. Legacy profile launchers attach to
the same listener and retain the original profile and control state.

## Views

| View | Records and controls |
| --- | --- |
| Onboarding | Objective, saved jobs, prerequisites, clarification and exact-plan approval |
| Supervisor | Coordinator state, lifecycle controls, milestones and requirements |
| Engineering Teams | Role assignments, task board and attempt evidence |
| Independent QA | Requirement status, review requests and linked attempt evidence |
| Infrastructure | Owned instances, lease cancellation, image inventory and recipe controls |
| KPIs | Delivery series, metric samples and invocation cohorts |
| Settings | Default and role overrides, named native connections and connection checks |

Settings changes apply to subsequent invocations. Unsaved form edits are
retained while navigating views. Record details and the evidence endpoints
expose bounded summaries. Historical observations and current verification
can differ after a candidate or gate changes. Unknown usage and costs remain
unknown.

KPI filters select a UTC date window and a role, engine, provider, connection,
model or settings revision. The chart and tables use the same filtered response.
Named connections can reference operator environment variable names through
the Settings editor. Never enter credential values in that editor.

## Routes

| Route | Purpose |
| --- | --- |
| GET / | Read-only browser shell |
| GET /api/status, /api/snapshot | Coordinator, onboarding and project projections |
| GET /api/history?offset=0&limit=50 | Paginated cycle history |
| GET /api/evidence/ID | Retained attempt evidence summary |
| GET /api/kpis | Metric cohort projection |
| GET /api/settings, /api/catalog | Revisioned settings and provider catalog |
| GET /api/connections | Connection-test history |
| GET /api/infrastructure, /api/agency-leases | Native inventory and actionable project leases |
| GET /api/session | Local session information |
| POST /api/control | Operator mutation |
| POST /control | Bearer-authenticated machine control |

Browser mutations require an operator session, matching Origin and
`X-Supervisor-CSRF`. Send JSON containing `action`, `data` and a unique
32-character lowercase hexadecimal `request_id`. Reuse the same ID only for
a retry of the identical request. Settings and infrastructure mutations bind
to their displayed revision. Stale revisions return HTTP 409. Plan approval
binds to the displayed plan hash. The dispatcher rejects unknown actions.
Machine clients use the restricted endpoint file in the canonical control
directory. Do not share its bearer token.

The KPI endpoint accepts `since`, `until`, `role`, `engine`, `provider`,
`connection`, `model` and `settings_revision` as single-valued query
parameters. The end date is exclusive. Resume requests made while a prior
coordinator is draining must be retried after that process exits.

## Implementation

`local_service.py` owns the listener, discovery, jobs and lifecycle dispatch.
`service_web.py` owns browser projections and mutation routing.
`dashboard_data.py` projects lifecycle and evidence records. Static assets
live in `dashboard_static/`. Settings are validated by `engine_settings.py`.
Native operations use the operator-selected installation.

## KPI filters

`/api/kpis` accepts UTC `since` and `until` bounds and optional
`role`, `engine`, `provider`, `connection`, `model` and
`settings_revision` values. Invocation filters apply to usage and cost
cohorts. Current scope and platform coverage remain current. The end
of a time window is exclusive. Missing usage and cost remain unknown.
Observed blocker intervals are partial between scheduler observations.

Task, queue, attempt and outcome filters select the historical cohort. Task
and queue also constrain current scope. Revision history remains available
for retry calculations when an attempt or outcome filter is selected.
Service-level observations retain their separate service cohort.

### QA observation diagnostics

The cycle evidence projection includes the recorded QA rejection reason,
local observation ID, measured disposition, original command exit code,
workspace integrity reason and whether a result was reused. Collection and
integrity failures are classified as unavailable checks in the current metric
projection. A missing or invalid selection and incomplete independent review
have their own blocker categories.

The current candidate was exercised through neutral and prepared service views, desktop and narrow browser layouts, single-use operator authorization, CSRF and stale revision rejection, durable settings idempotency and restart. Image selection through the ordinary service recorded completed compatible rollback and a failed unavailable selection.

Recorded model-invocation cohorts include interrupted invocations when their lifecycle records exist. Token and cost totals count only reported values; sample and coverage fields retain unknown usage. The model-start metric separately counts recorded starts.

### Onboarding stage records

The Onboarding view presents the approved discovery contract, provisioning
checkpoint and local execution-readiness measurement with their dependencies
and blockers. The existing operator-authorized submission path supports a
bounded readiness-only continuation. The profile's normal independent QA
and release gates retain their original authority.

### Stage timing

Stage measurements distinguish recorded running intervals from the wall
interval between checkpoints. Unmeasured waits remain unknown. Review the
current capability disposition before continuing a blocked readiness operation.

## Native resource measurements

Native acquisition timing uses durable lease identities. Historical leases without timestamps remain unknown and repeated status reads do not create activity.

The current criterion projection and lifecycle history are derived separately
from the same approved scope. Recorded control and binding receipts contribute
to intervention counts, with duplicate receipts counted once.
## Fresh and retained check effort

Cycle resource details distinguish fresh check seconds, retained original seconds, fresh host batches and unique receipt counts. Unknown legacy measurements are reported separately. These values describe recorded work and can differ from elapsed wall time.

## Operational scorecard

The KPIs view and `/api/kpis` expose four categories of measurement over the
same recorded cohort: code quality and maintainability, execution efficiency,
independent QA efficiency and quality, and autonomous execution reliability.
The response retains the metric dictionary, measurement window, filters,
checkpoint and approved-plan hash, and reports unrecorded measurements as
unavailable. Static source complexity and independently adjudicated defect
measures require their own actual analysis evidence.

For an approved supplied acceptance matrix, the response reports distinct
original requirement coverage, platform obligation coverage, and derived
engineering delivery separately. An original requiring two platforms is
fully verified only when both associated platform rows have current verified
proof. Approved native obligations remain attributed to their platforms even
while a provider or other prerequisite is unavailable. These approved matrix
totals describe the complete current plan, including when selecting a task
or queue in the historical KPI filters.

Both unified service status and its browser projection resolve the active
profile's approved revision and configured runtime. After a reviewed migration,
the command response provides the active plan path and the retained original
intake plan path. The readiness projection continues to require verified
runtime and native role evidence.
