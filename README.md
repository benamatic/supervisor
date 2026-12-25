# Supervisor

An AI software engineering agency powered by Codex. Supervisor turns a requested roadmap into scoped work, coordinates engineering and independent QA, and preserves approved goals through Python governance.

## Start with an existing project

With Git, Python and Codex installed, run from the product root.

```powershell
git clone https://github.com/benamatic/supervisor.git supervisor
python -B supervisor/tools/onboard.py
```

Open the product root in Codex and ask the session agent to complete the full roadmap using Supervisor. The agent should supply the project context and delegate local execution when authorized. Project execution requires a supported Windows environment and a pinned runtime.

## Documentation

- [Documentation index](documentation/README.md)
- [Product goals](documentation/product-goals.md)
- [Prioritized roadmap](documentation/roadmap.md)
- [Implementation status](documentation/implementation-status.md)
- [Repository file reference](documentation/reference/files.md)
- [Getting started](documentation/getting-started.md)

The implementation status distinguishes inspected capabilities from demonstrated results. Native QA requires separately provisioned, authorized infrastructure.

## License

[MIT](LICENSE) · [Notices](NOTICE.md)
