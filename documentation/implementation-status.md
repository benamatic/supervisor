# Implementation status

Supervisor provides governed adoption, scoped engineering, independent QA and release checks. The supported workflow requires a compatible Python runtime, Git and an authorized Codex installation. Native acceptance additionally requires a provisioned provider and candidate-specific evidence.

## Verification boundaries

The repository includes focused tests for onboarding, execution, recovery, protected evidence and installation. A passing fixture establishes only the behavior exercised by that fixture. Live provider capabilities require independent verification on the configured infrastructure.

See the [roadmap](roadmap.md) for planned work and [native QA](native-qa.md) for operational prerequisites.

The current release candidate remains on hold for Linux graphical acceptance. A compatible authorized sealed Linux base with a working QEMU Guest Agent channel and graphical session is required to verify the changed host visual path.
