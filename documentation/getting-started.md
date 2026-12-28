# Getting started

Supervisor v0.4.2 provides a local browser dashboard and CLI for one conversational intake, exact approval and independent sprint delivery. Use [Infrastructure and final testing](infrastructure-042.md) to prepare test resources and inspect QA results. [Implementation status](implementation-status.md) records demonstrated behavior and remaining qualification.

## Prerequisites

Use a Windows coordinator with Git, Python and an installed, authenticated Codex CLI. Model calls use the selected native account. Product checks require the appropriate pinned runtime, which can be supplied in an operator-owned runtime profile. Windows AppContainer and job-object support are validated when relevant to execution. Explicit native effects require a compatible managed Windows or Linux resource and actual independent observation. See [native QA](native-qa.md).

A read-only inspection of available host tools and any bound runtime is available from the Supervisor checkout.

```powershell
$Control = 'G:/Projects/reading-list-control'
New-Item -ItemType Directory -Path $Control -Force
python -B tools/supervisor.py onboard --workspace $Control --doctor
```

This observes the host and any approved runtime binding. It does not launch Codex, execute product checks or establish guest readiness.

## Start the local service

From the reviewed Supervisor source checkout, start the loopback service against the existing control anchor.

```powershell
python -B tools/supervisor.py serve --workspace $Control
```

Open the private **Operator dashboard** link printed in the terminal. Links expire after ten minutes and can be used once. If needed, request another link in a second terminal.

```powershell
python -B tools/supervisor.py operator-link --workspace $Control
```

The service itself does not authorize engineering. It supports new and existing product requests through the same Onboarding view. Docker and VMs are unnecessary for the local dashboard.

## Use a verified local installation

Extract the reviewed release-candidate source ZIP and install into an operator-selected directory outside the product source. Use a separate prefix for manual candidate evaluation.

```powershell
$Prefix = 'G:/Supervisor'
python -B tools/install_supervisor.py --prefix $Prefix
python -B "$Prefix/supervisor.py" serve --workspace $Control
```

The installer verifies the source release manifest, writes a content-addressed version and updates its current version pointer. Older installations remain available. The installed launcher accepts the same common commands as the source entry point. Keep an old project's compatible pinned release available until a reviewed migration is complete.

## Submit, review and approve

Enter the objective and optional location, target and references in the dashboard. Supply any selected reviewed runtime profile at approval. The CLI equivalent works from another terminal with the same control anchor.

```powershell
python -B tools/supervisor.py submit --workspace $Control --name "Reading list" --objective "Build a persistent reading list"
python -B tools/supervisor.py status --workspace $Control --json
```

Use the returned job ID to inspect asynchronous intake work. Read the generated contract and HTML review before giving corrections or explicitly approving its latest hash. Approval starts the authorized original sprint workflow.

Use `--location PATH_OR_GITHUB_URL` for an existing product and `--spec PATH` for a supplied specification. The [project workflows](user-guide.md) explain review, source scope, optional runtime inputs and continuation.

The default control storage is `LOCALAPPDATA/Supervisor/projects/`, keyed by the anchor location. Product source and control records must stay disjoint. Selecting a G: product folder or installing the launcher on G: does not move the default control records off the system disk. Check space at all involved storage locations.

Use [operations and recovery](operations.md) to inspect, pause or resume a project. Subsequent complex application testing focuses on Windows and Linux. Historical demonstrations are recorded in their own release and milestone evidence. Opening the Web UI is a local service operation.
