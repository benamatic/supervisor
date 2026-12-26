# Supervisor

Supervisor helps your AI coding assistant finish software projects. It organizes the work, coordinates coding agents, and independently checks whether the software works.

## Get started

On a Windows computer, install Git and Python 3.12 or later, and authenticate your chosen native coding CLI. Open a terminal in the folder containing your software project and run these two commands.

```powershell
git clone https://github.com/benamatic/supervisor.git supervisor
python -B supervisor/tools/supervisor.py serve
```

This is Supervisor v0.3.10. Codex and Linux QEMU software emulation were verified for the recorded neutral workflows. Current Windows live dynamic acceptance requires a separately verified compatible resource. Review the [capability status](documentation/public/capabilities.md) before configuring execution.

Leave Supervisor running and open the **Operator dashboard** link printed in the terminal. The link is single use and expires after ten minutes. Run `python -B supervisor/tools/supervisor.py operator-link` from the same project folder to obtain another link. Keep the link private. Open your project in your coding assistant and give it a request like this.

> Use Supervisor running for this project. Finish the remaining work on my roadmap and independently verify that the application works. Ask me if you need a decision or permission.

Supervisor will guide your AI through project setup, report any missing runtime or VM requirements, and show progress. You can review the plan or delegate the work, pause it, and resume later.

## Supported platforms

| What you want to build | Support |
| --- | --- |
| Windows applications | Supported, with a configured Windows VM |
| Linux applications | Supported, with a configured Linux VM |
| Android and iOS applications | Experimental and incomplete |

The supported coordinator host is Windows. Codex is the verified execution engine. Settings also expose experimental, unverified Claude Code, OpenCode and GitHub Copilot CLI routes. Provider availability depends on the selected engine, native authentication and model. Execution also requires a pinned Windows Python runtime and the relevant configured VM and toolchains. The Infrastructure view exposes owned VM and image controls when a native installation is configured.

The dashboard and control API share the Python service. Onboarding, Supervisor, Engineering Teams, Independent QA, Infrastructure and KPIs show project records. Use Settings to choose a default engine and model, configure named native connections or override individual roles. Review onboarding and approval requests before starting work. Live provider and VM readiness must be verified for your installation. See the release notes for the verified scope and remaining platform and recovery work.

## Learn more

- [Quickstart and setup](documentation/public/quickstart.md)
- [Project workflows](documentation/public/adopt.md)
- [Windows and Linux VM setup](documentation/native-qa.md)
- [All documentation](documentation/public/index.md)

Released under the [MIT License](LICENSE).

See [implementation status](documentation/implementation-status.md) for the current v0.3.10 verification scope and remaining prerequisites.
