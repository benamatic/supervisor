# Native execution engines

## Shared settings in 0.4.4

**This computer → Engine** stores role settings, named connection references, connection checks and the OpenCode catalog under `%LOCALAPPDATA%\Supervisor\engine` for the current Windows account. The first upgraded dashboard seeds this directory from its existing selection. Other workspaces cannot replace it on startup. Older settings files remain in place. Native providers retain credentials. Standalone profiles outside the managed control tree retain their original settings locations.

The recovery model is shared. The **Independent QA** recovery switch is saved separately for each project.

Changes apply to subsequent invocations across managed workspaces, including queued intake workers. Existing invocations retain their selections. Sharing agent preferences grants no additional project permissions and shares no conversations or attachments.

## Current release scope

Codex is the v0.4.0 execution engine for all active departments. The v2 runtime requires a Codex role selection and rejects other execution engines. Additional engines and harness qualification belong to v0.5.0. The engine catalog and retained provider adapters are groundwork for that expansion. Installed binaries, catalog entries or successful connection probes do not establish independent engineering, QA or completed projects.

| Department | Actual role |
| --- | --- |
| Onboarding and independent intake assurance | Gather evidence, propose the canonical project contract and verify consequential requirements. |
| Engineering | Work on the trusted isolated stage, following the engineering constitution and existing approved ownership. |
| Independent QA | Select an authorized observation; host-side tools measure and independently validate actual effects. |
| Temporary blocker recovery | Investigate and correct specific evidenced blockers using bounded permitted actions. |

The deterministic Python coordinator owns approval, scheduling, evidence admission and final completion. Engineering receives the [six-principle constitution](../../supervisor/templates/engineering_constitution.md) through its actual prompt. The invocation receipt records the prompt identity and constitution version/hash. The selected model and effort may be configured in the local Codex settings.

## Operator configuration

The revisioned `agency/engine-settings.json` in the project control directory stores a default and department overrides. [agent_settings.py](../../supervisor/agent_settings.py) and [engine_settings.py](../../supervisor/engine_settings.py) recognize current roles and retain compatibility with earlier settings. Changes apply to subsequent invocations. A migration conflict in older area-specific presets must be reviewed.

Configure authentication with the native Codex CLI. Named nonsecret connections may reference an existing developer account or operator-owned `CODEX_HOME`. The browser settings editor accepts the connection descriptor and environment variable **names**, never credential values. `provider-connections.json` is a revisioned registry mapping names to engine, provider and native profile with optional variable-name mappings. Actual credential values remain outside Supervisor's control documents and product source.

The [dashboard](dashboard.md) exposes existing settings and explicit bounded connection tests. A connection check establishes only the recorded response of the selected engine. In v0.4.0 configure Codex for intake, Engineering, Independent QA and recovery.

## Invocation boundary

[sprint_runtime.py](../../supervisor/sprint_runtime.py) builds the role invocation against the exact assignment, schema, candidate and permitted read roots. [codex_access.py](../../supervisor/codex_access.py) enforces the protected execution permission profile. [engines.py](../../supervisor/engines.py) constructs commands and parses terminal events. [engine_probe.py](../../supervisor/engine_probe.py) retains bounded connection-test results.

The trusted host verifies returned data, candidate identity and scope. An independently observed QA effect and current applicable receipts remain necessary. Reported model and usage, when available, are retained with the invocation; unknown token, cost or usage values remain unknown.

## Deferred engine integration

Claude Code, OpenCode and GitHub Copilot routes remain in the source for development and compatibility. Their catalog or legacy invocation examples do not establish supported v2 execution. VS Code/Cursor and other harness integrations are also future work. See the [multi-harness plan](../multi-harness-plan.md) for the intended expansion and the [historical v0.3.13 reference](https://github.com/benamatic/supervisor/blob/v0.3.13/documentation/reference/engines.md) for earlier adapter experiments.
