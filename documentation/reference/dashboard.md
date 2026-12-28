# Dashboard and HTTP API

## Current v0.4.0 boundary

Supervisor's browser dashboard is a local operator interface to the same deterministic project workflow that the CLI uses. It requires the local Python service and a browser. There is no Docker dependency for the dashboard.

```powershell
python -B tools/supervisor.py serve --workspace CONTROL
```

The printed **Operator dashboard** link is private, expires after ten minutes, and is single-use. Request another with `python -B tools/supervisor.py operator-link --workspace CONTROL`. The foreground service can be stopped with Ctrl+C. The service anchor identifies the existing intake and profile; it is independent of the product source location.

## Views and ownership

| View | Current purpose |
| --- | --- |
| Onboarding | Conversational objective, optional local repository or GitHub source, nonsecret context and attachments, exact current review, correction and explicit approval. |
| Supervisor | Current sprint and criteria, active operation, blockers, release-readiness reason, completion and delivery details, lifecycle controls. |
| Engineering Teams | Scoped sprint progress and recorded assignment evidence. |
| Independent QA | Current candidate and criterion-target observations, outstanding independent work and evidence references. |
| Infrastructure | Inspect operator-owned native registrations and leases and manage separately authorized resources. |
| KPIs | Recorded usage and metric observations where the relevant projection exists. |
| Settings | Nonsecret default and departmental Codex engine selection, named connection and configuration. |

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

Ordinary approved actions include `submit`, `clarify`, `approve`, `job`, `pause`, `resume`, `stop`, `release-check`, eligible `qa-request` and exact `resolve-blocker`. The latter receives the precise response object described in [command reference](cli.md#exact-blocker-responses). Submitting an operator response cannot itself manufacture readiness or acceptance.

## Implementation

- [service_web.py](../../supervisor/service_web.py) routes browser actions and read-only projections.
- [local_service.py](../../supervisor/local_service.py) owns service discovery, jobs, authenticated lifecycle dispatch and approvals.
- [dashboard_data.py](../../supervisor/dashboard_data.py) produces bounded read-only snapshots, retained evidence and metrics. [completion.py](../../supervisor/completion.py) owns the actual project verdict.
- [dashboard_static/operations.html](../../supervisor/dashboard_static/operations.html) and [app.js](../../supervisor/dashboard_static/app.js) are the operator presentation.
- [engine_settings.py](../../supervisor/engine_settings.py) verifies persisted settings and revisions.

Older stage projections, compiled-plan approval and historical QA-policy screens are available in the pinned [v0.3.13 reference](https://github.com/benamatic/supervisor/blob/v0.3.13/documentation/reference/dashboard.md). The current dashboard works with v2 approval and does not implicitly migrate a legacy profile.
