# Getting started

## Prerequisites

The project execution path uses Windows, Git, Python 3.12 or later, an authenticated Codex CLI and a separately provisioned Python runtime. Project checks require executables inside the pinned runtime. Windows AppContainer and job-object support are validated at execution. The runtime must contain the dependencies needed by the product checks. Native environments have additional [setup requirements](native-qa.md).

Run the host check from the Supervisor checkout.

```powershell
python -B tools/onboard.py --doctor
```

This checks the host, Git, Codex and login status. It does not prove that isolation or a guest is ready. Codex calls use the authenticated account and may consume usage.

## Existing project

From the product root, clone Supervisor into a subdirectory.

```powershell
git clone https://github.com/benamatic/supervisor.git supervisor
python -B supervisor/tools/supervisor.py serve
```

Leave the service running. Open the product root in Codex and ask the session
agent to complete the project and its full roadmap using Supervisor. The agent
can inspect readiness with `python -B supervisor/tools/supervisor.py status --json`
and submit the objective through the [local service](public/commands.md).
The service starts without authorizing work.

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

For Linux desktop acceptance, follow the [Debian 12 graphical base recipe](native-qa.md#debian-12-graphical-qemu-base) and select the verified installation with `--native-qa-root` during onboarding.
