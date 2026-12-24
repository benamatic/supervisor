# Supervisor

Supervisor uses Codex to turn a software project roadmap into scoped engineering work, run independent QA, and track what is ready to deliver.

## What it does

- Adopts an existing project and organizes its requirements into an approved execution plan.
- Stages engineering changes separately and checks them before promotion.
- Runs independent QA with project tests and configured browser or native providers.
- Tracks progress, blockers, and evidence in a local dashboard. The release gate checks the evidence against the current candidate.

## Get started

For project execution, use Windows with Git, Python 3.12 or later, an authenticated Codex CLI, and a separately provisioned Python runtime. Run these commands from your project root.

```powershell
git clone https://github.com/benamatic/supervisor.git supervisor
python -B supervisor/tools/onboard.py --doctor
python -B supervisor/tools/onboard.py
```

The last command writes the kickoff instructions and prints their location. Open your project root in Codex and give it the kickoff instructions and your roadmap.

> Use Supervisor to complete this project's roadmap. Read the kickoff file and the project requirements, then prepare a plan.

The [getting-started guide](documentation/getting-started.md) covers direct CLI adoption, runtime setup, and a disposable example. Live browser and native QA use [separately configured providers](documentation/native-qa.md).

## From roadmap to release

1. Give Supervisor the project source, milestones, and acceptance criteria. Review the proposed plan, or authorize Supervisor to approve and execute it locally.
2. Follow the work in the dashboard. Supervisor stages changes, runs protected checks, and asks independent QA to verify the candidate against the approved requirements.
3. Run `release-check` on the project profile before shipping. It verifies that the required evidence still matches the current candidate.

## Documentation

- [Project workflows](documentation/user-guide.md) for approval, execution, and release checks
- [Operations and recovery](documentation/operations.md) for blocked work and interrupted runs
- [Architecture](documentation/architecture.md) for responsibilities and trust boundaries
- [Documentation index](documentation/README.md) for the complete reference

## License

[MIT](LICENSE) and [third-party notices](NOTICE.md)
