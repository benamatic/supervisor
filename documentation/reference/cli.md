# Command reference

The optional [Windows Sandbox lab](../qa-toolset-status.md#windows-sandbox-lab) uses `sandbox-qa prepare`, `sandbox-qa scout` and `sandbox-qa qualify`.

## 0.4.4

Add `--independent-qa` to `submit` or the initial `onboard` request to require independent verification. Without it, local delivery records skipped checks and `release-check` remains false. Use `qa-request` to retry eligible final checks on an unchanged QA-enabled project. With Assisted QA enabled, a blocked check can proceed to bounded Recovery and a verified retry within the same command. It cannot start Engineering.

## v0.4.1 entry points

Direct and service submission share the same request validation. The service still accepts `--runtime` as an alias for `--runtime-profile`. Use an operator-owned runtime profile for resource selection. Retired `--mode`, delegation, planning-only, preparation, readiness, continuation, commands-file and native-root options are outside the current submit interface. Use the pinned legacy release with an existing legacy profile.

Use the common entry point [tools/supervisor.py](../../tools/supervisor.py) from the source checkout, or the installed `supervisor.py` launcher from its installation directory. The user-facing coordinator is the local authenticated service. Commands operate on one existing workspace anchor (an existing directory); use the same anchor for intake, approval, lifecycle control and operator links. Project source can reside elsewhere. The service creates control state separately under the user data directory.

From a source checkout on the Windows coordinator, in PowerShell:

```powershell
$Control = 'G:\Projects\my-project-control'
New-Item -ItemType Directory -Force -Path $Control
python -B tools/supervisor.py serve --workspace $Control
```

Open the private **Operator dashboard** URL that the foreground service prints. Docker and VM setup are optional capabilities selected only when an approved observation needs them.

| Common command | Purpose |
| --- | --- |
| `serve --workspace CONTROL` | Start the loopback service for the anchor. |
| `operator-link --workspace CONTROL` | Request a fresh single-use operator link from the running service. |
| `status --workspace CONTROL` | Read intake and current project state. |
| `submit --workspace CONTROL --name NAME --objective TEXT` | Start a conversational intake job. Optionally supply source location, references, attachments and reviewed runtime inputs. |
| `job --workspace CONTROL --id JOB_ID` | Inspect a durable submission, clarification or approval job. |
| `clarify --workspace CONTROL --intake-id ID --reviewed-sha256 HASH --answer TEXT` | Answer or correct current intake. Include the current hash when the review exists. |
| `approve --workspace CONTROL --intake-id ID --sha256 HASH` | Approve the exact current contract and start eligible work. |
| `pause --workspace CONTROL`, `resume --workspace CONTROL`, `stop --workspace CONTROL` | Control the current project without changing its approval or evidence. |
| `qa-request --workspace CONTROL` | Request an eligible outstanding independent observation through the same coordinator. |
| `resolve-blocker --workspace CONTROL --response-file RESPONSE.json` | Record an exact blocked-operation response. |
| `release-check --workspace CONTROL` | Read the current project completion verdict. Exit status distinguishes ready from pending or blocked. |

`submit`, `clarify`, `approve` and `job` use the running service. Commands write JSON to standard output. The service endpoint and credentials are local, operator-owned data. `--json` is accepted by the service parser. Do not publish private operator URLs.

## Direct conversational intake

[tools/onboard.py](../../tools/onboard.py), also available through `tools/supervisor.py onboard`, works without a manually started browser service.

```powershell
python -B tools/supervisor.py onboard --workspace CONTROL --name "My project" --objective "Finish the requested milestone" --location PRODUCT_ROOT --spec MILESTONE.md --acceptance-matrix ACCEPTANCE.json --handoff HANDOFF.md
python -B tools/supervisor.py onboard --workspace CONTROL --stage-status
python -B tools/supervisor.py onboard --workspace CONTROL --doctor
python -B tools/supervisor.py onboard --workspace CONTROL --intake-id ID --reviewed-sha256 HASH --clarification "Clarify the reviewed requirement"
python -B tools/supervisor.py onboard --workspace CONTROL --intake-id ID --approve NEW_HASH
```

Omit `--location` for a new managed source. A local folder or HTTPS GitHub repository URL can be supplied. `--repository-ref` identifies a repository revision. Repeated `--reference` and `--attachment` options supply accessible nonsecret evidence. `--editable-path` bounds editable product paths. `--target-platform windows` or `linux`, with optional `--allowed-platforms` including the target, constrains intended platforms. `--runtime-profile PROFILE` supplies an operator-owned profile with compatible runtime and resource pins. The actual contract records the approved target and capability; selecting Windows or Linux alone does not require a VM for an ordinary local CLI.

The direct commands `--objective`, `--clarification` (alias `--answer`), `--approve`, `--stage-status` and `--doctor` are mutually exclusive. Doctor inspects host tools and approved runtime inputs without launching a worker. A reviewed correction receives a fresh digest. Review the whole HTML contract before approving its exact digest.

## Approved profile entry point

Use [supervisor/agency.py](../../supervisor/agency.py) when operating an already approved v2 profile directly. This boundary accepts a **profile JSON path**, unlike the service commands that take the workspace directory.

```powershell
python -B supervisor/agency.py --config PROFILE.json status
python -B supervisor/agency.py --config PROFILE.json release-check
python -B supervisor/agency.py --config PROFILE.json resume
```

Other v2 subcommands are `inspect`, `run`, `serve`, `pause`, `stop`, `qa-request`, `resolve-blocker --response-file RESPONSE.json`, and `reconcile --acknowledge`. `serve --resume` explicitly resumes after a stop. `--cycles` is reserved for bounded trials on `run`, `resume` or `serve`; ordinarily resume proceeds without a cycle limit. `reconcile --acknowledge` is used only after inspecting outstanding owned effects.

The protected coordinator, not a repeated phase selector, chooses the next assignment. Project completion depends on the current applicable independent observations. `qa-request` cannot skip an active assignment or unresolved blocker. Direct `release-check` reads recorded status without launching the application.

## Exact blocker responses

When the recovery path records a user request, retain its exact identifiers. The bounded response JSON contains these fields:

| Field | Value |
| --- | --- |
| `request_id`, `blocker_id` | The current request and blocked operation's blocker ID. |
| `contract_sha256`, `operation_id` | The reviewed contract and stopped operation. |
| `checkpoint_manifest_sha256`, `candidate_manifest_sha256` | Current verified preparation and candidate identity. Candidate may be null when no candidate exists. |
| `response_id` | Unique operator response identifier. |
| `answer_or_resource_ref` | Nonsecret answer or authorized resource reference. |

Copy identities from the recorded request. Do not include credentials. Use the service or direct profile command above. Trusted code verifies the current binding and actual readiness before retrying the same operation. A scope or authority change needs revised approval.

## Runtime and native configuration

The core workflow does not provision new providers as part of every run. When a contract requires a specific registered native observation, the approved runtime profile must contain the applicable Windows/Linux recipe and matching typed checks. Consult [native QA](../native-qa.md) and [native contracts](native-contracts.md). Use the existing reviewed `python -B tools/bind_execution.py --profile PROFILE.json --review REVIEW.json` path only when the review is appropriate to the actual stopped profile, contract, checkpoint and resource digest.

## Migration from v0.3.x

Use the matching pinned release for an existing legacy profile, or explicitly convert a quiescent copied profile:

```powershell
python -B tools/supervisor.py migrate-v03 inspect --legacy-release PINNED_RELEASE --profile OLD_PROFILE --destination NEW_CONTROL
python -B tools/supervisor.py migrate-v03 migrate --legacy-release PINNED_RELEASE --profile OLD_PROFILE --destination NEW_CONTROL --approve REVIEW_HASH --transfer-ownership --legacy-service-stopped
python -B tools/supervisor.py migrate-v03 validate --legacy-release PINNED_RELEASE --profile OLD_PROFILE --destination NEW_CONTROL
```

The reviewed rollback entry is `migrate-v03 rollback --legacy-release PINNED_RELEASE --destination NEW_CONTROL --approve REVIEW_HASH --acknowledge-ownership-return`. Rollback requires a stopped imported checkpoint that has never dispatched v2 work and still matches the reviewed original. See [sprint workflow](../sprint-workflow.md) for migration evidence and ownership. Protected tests and original criterion IDs survive conversion; incompatible historical observations remain pending.

## Local installation and supporting tools

| Command | Role |
| --- | --- |
| `python -B tools/install_supervisor.py --source RELEASE_ROOT --prefix INSTALL_ROOT` | Validate and install an inventory-bound release into a versioned local installation. |
| `python -B tools/install_supervisor.py --source RELEASE_ROOT --write-manifest` | Release-preparation operation that writes the source inventory. |
| `python -B tools/native_setup.py status --root NATIVE_ROOT` | Read registered native capability status. |
| `python -B tools/native_setup.py --help` | Discover current setup and enrollment options. Setup and repair require explicit authorization. |
| `python -B tools/provision_runtime.py --installer INSTALLER --sha256 HASH --prefix RUNTIME_DIRECTORY` | Prepare a reviewed pinned Windows Python runtime. |

The former compiled-plan intake, `prepare demo/project`, delegated legacy workflow, and implicit legacy profile migration require their [v0.3.13-compatible release](https://github.com/benamatic/supervisor/tree/v0.3.13). Do not use those old commands to bootstrap a new v0.4.0 project. See the [tool ownership reference](tools-modules.md). Additional engines and provider qualification remain future work.
