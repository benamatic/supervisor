# Getting started

## Prerequisites

The project execution path uses Windows, Git, Python 3.12 or later, an authenticated Codex CLI and a separately provisioned Python runtime. Project checks require executables inside the pinned runtime. Windows AppContainer and job-object support are validated at execution. The runtime must contain the dependencies needed by the product checks. Native environments have additional [setup requirements](native-qa.md).

Run the host check from the Supervisor checkout.

```powershell
python -B tools/onboard.py --doctor
```

This checks the host, Git, Codex and login status. Codex calls use the authenticated account and may consume usage. Execution also checks the configured runtime and Windows isolation. A live QA provider needs its own setup and readiness check.

`--runtime` points to the root of a standalone Windows Python installation, outside the project source and Supervisor checkout. Use the prepared runtime directory in place of the example below. Put the dependencies that protected checks need in that runtime before preparing the profile. See the [runtime contract](reference/contracts.md) for how Supervisor pins the runtime and command configuration.

## Existing project

From the product root, clone Supervisor into a subdirectory.

```powershell
git clone https://github.com/benamatic/supervisor.git supervisor
python -B supervisor/tools/onboard.py
```

Open the product root in Codex. Ask the session agent to complete the project and its full roadmap using Supervisor, with ordinary local planning and execution delegated if desired. The agent reads `supervisor/AGENTS.md`, gathers the actual evidence and invokes adoption. The kickoff can be created before selecting a mode.

For direct operation from that same product root, supply the actual runtime and documents.

```powershell
$Runtime = 'C:/SupervisorTools/python'
python -B supervisor/tools/onboard.py --mode adopt --objective 'Complete the product roadmap' --spec ./roadmap.md --runtime $Runtime --delegate
```

Omit `--spec` if the objective and available project evidence already express the milestone. Use `--acceptance-matrix PATH` for a JSON matrix with unique IDs and `--handoff PATH` for session context. Add `--reference PATH` for each targeted nonsecret document. Adoption of the current root selects a separate control directory under the user's Supervisor projects directory. The command prints its location. A nested Supervisor checkout is excluded from the editable inventory when safe to do so.

For a product elsewhere, use `--workspace CONTROL --source PRODUCT` with adoption. Keep the control workspace outside the source. See [project workflows](user-guide.md) for approval and continuation.

## Disposable calculator

From the Supervisor checkout, choose a new directory outside the source and runtime.

```powershell
$Runtime = 'C:/SupervisorTools/python'
$Demo = 'C:/SupervisorWork/calculator-demo'
python -B tools/prepare.py demo --workspace $Demo --runtime $Runtime
python -B supervisor/agency.py --config "$Demo/project.json" inspect
python -B supervisor/agency.py --config "$Demo/project.json" resume --cycles 1
python -B supervisor/agency.py --config "$Demo/project.json" status
```

The demo copies the failing calculator and pins a protected check. A bounded cycle is useful for inspection. Use the normal onboarding workflow for a full roadmap.
