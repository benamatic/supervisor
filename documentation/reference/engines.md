# Native execution engines

The service stores nonsecret engine settings in the project control directory
under `agency/engine-settings.json`. Existing Codex area presets are read when
no new settings file exists. The default and area overrides include onboarding.
Changes take effect at the next invocation. Each invocation retains its selected
settings and revision alongside observed session, model and usage when reported.

## Routes

| Engine | Provider routes | Native interface |
| --- | --- | --- |
| Codex | OpenAI | Restricted `codex exec` with a fresh session |
| Claude Code | Anthropic, Amazon Bedrock, Google Vertex | Headless Claude with tools disabled |
| OpenCode | OpenAI, Anthropic, Copilot, Bedrock, Google, Vertex, Azure and discovered providers | Pure JSON run with permissions denied |
| GitHub Copilot | GitHub Copilot | Headless Copilot with tool access restricted |

VS Code users can initiate the same project through the shared CLI. The
Copilot CLI account and model catalog determine availability. Configure
credentials with the native CLI or its documented cloud credential chain.
Bedrock requires model access and region, Vertex requires project and location
with application default credentials, and Azure requires the native provider's
endpoint and deployment configuration. The browser never accepts credentials.
OpenCode catalog discovery reports installed catalog entries, which can include
models without an authenticated connection.

Settings provides an explicit bounded connection test for a saved selection.
It sends a small native request and records its result locally. A successful
connection test establishes a model response, without establishing product
acceptance or unrestricted tool access. Unsupported models, reasoning options,
missing accounts and failed runtime commands remain blockers.

## Role boundary

Codex retains the existing restricted permission profile. Other engines receive
bounded, host-selected text and run with native tools disabled. Engineering
returns a structured proposal containing text replacements. The trusted host
checks the role result, approved path scope, link boundaries and original file
hashes before applying replacements in the disposable stage. Binary changes,
deletions and oversized scopes require Codex or a narrower assignment. Existing
independent checks and promotion gates still decide acceptance.

The native bridge requires a successful terminal event and a fresh session
identity. Reported model mismatches are rejected. Unknown usage and cost remain
unknown. Native role support depends on the installed CLI's event format and
permission flags and requires verification on that installation.

## Named connections

The nonsecret `provider-connections.json` registry has version 1 and a
`connections` object keyed by operator-chosen name. Each entry contains
`engine`, `provider` and `native_profile`. A preset may refer to the name
with its `connection` field. The selected route must match the registry.
The resolved selection carries the profile and descriptor digest so a retry
can retain the original selection. Registry updates use revision checks.

Named connections can additionally include an `environment` object mapping
native variable names to operator environment variable names. Values are
resolved at invocation time and never written to the registry. For example,
an OpenCode Gemini connection may map `GEMINI_API_KEY` to `WORK_GEMINI_KEY`.
Codex uses an absolute existing `CODEX_HOME` directory. Claude supports
Anthropic credentials and explicit Bedrock, Vertex and Foundry settings.
Copilot accepts GitHub token variables. OpenCode accepts supported native
provider variables or an explicitly provisioned `XDG_DATA_HOME` containing
the native account. Missing variables and unsupported mappings fail before
invocation. The legacy profile-only form supports AWS profiles and Cloud SDK
configuration names. Vertex application default credentials remain separate
from the Cloud SDK configuration. Configure credentials outside Supervisor.
OpenCode V1 runs with a separate session
database and a deny permission policy. V2 requires a separate permission
implementation and is rejected by the bridge. A separate database does not
copy credentials from the user's database, so V2 account migration is not
performed.

## Local native evidence, 25 December 2026

A bounded actual Codex structured onboarding request returned `{"ok":true}`
with a fresh session and a terminal
completion. The requested model was `gpt-6-luna`. The CLI reported 12,266 input
and 18 output tokens. It did not report the actual model, provider or cost.
This is a connection check and does not establish a complete project run.

OpenCode 1.19.4 `big-pickle` did not complete within the 45-second bounded
request. Claude was absent from PATH. Copilot 1.0.109 was installed, with
authentication previously unverified. Cloud routes require a configured
native account, region or project, and model access. Alternate-only and mixed
engine project completion remain unverified.

OpenCode aliases resolve to the native Google or Azure provider ID. A
named connection for an additional OpenCode provider requires discovery in
the installed catalog and an explicit native data-home reference. These
selectors still require a successful bounded role check before use.

For v0.3.0, the approved supported engine scope is Codex. The alternate native CLI adapters and provider routes remain experimental and unverified.

### Invocation protocol records

Planning requires an observed terminal event. Engineering records the
invocation disposition, including timeout, interruption, missing terminal and
invocation error, alongside observed model/session/usage when supplied.
A protocol failure is an infrastructure rejection. A task timeout retains
its actual phase and reviewed recovery requirement. Readiness receipts and
role results do not substitute for independently observed product outcomes.

Guest-selection and guest-recovery calls use the same independent QA role,
with a narrower final-result schema containing the assignment binding,
context identity, disposition and guest observation requests. The bounded
live context is included directly when it fits. Actual actions and evidence
remain the responsibility of the existing trusted provider and runner.
# v0.3.9 selection boundaries

Codex guest selection uses a bounded structured result. The host validates
approved job identity or complete explicit transition intent and independently
checks measured evidence. Alternate live engine acceptance remains v0.4.0.
