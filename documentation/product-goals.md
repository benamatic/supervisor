# Product goals

Supervisor is an intelligent AI development agency. The current execution engine is Codex. A user should be able to install Supervisor through their coding harness, open an existing or new project, speak to the current session agent, and ask it to finish the full roadmap. The session already has context. The agency should gather missing information, plan, implement, independently verify and continue until the approved outcomes are complete or genuinely blocked.

The target is a consistent workflow across Codex, Claude Code, OpenCode, VS Code with GitHub Copilot and Cursor, with each available as an actual agency execution engine. Users choose their preferred harness and model, and may select different engines for different roles. The same governance and independent acceptance requirements apply across engines. See the [native engine reference](reference/engines.md) for this planned expansion.

## Responsibilities

| Owner | Intended responsibility | Implementation entry |
| --- | --- | --- |
| Session agent | Supply the objective, checkpoint, evidence, constraints and authority from the current conversation and project | [Onboarding](user-guide.md) |
| Intake | Collect missing consequential information and preserve the full milestone | `tools/adoption.py`, `tools/onboard.py` |
| Planner | Translate intent into the existing executable plan, dependencies and acceptance criteria | `tools/onboarding_plan.py`, `supervisor/approved_plan.py` |
| Engineering | Implement scoped assignments and repair confirmed failures | `supervisor/routed.py`, `supervisor/concurrent_engineers.py` |
| Independent QA | Install and exercise usable milestone and final candidates against approved user outcomes | `supervisor/qa_oversight.py`, `supervisor/native_qa/` |
| Python governance | Preserve approved objectives, constrain scope, track evidence and decide progression and completion | `supervisor/agency.py`, `supervisor/governance.py`, `supervisor/routed.py` |

These are responsibilities within one system. Some are implemented as Python orchestration and model phases rather than separate persistent agents.

## Definition of success

The full requested milestone retains its original requirements and acceptance outcomes. Eligible work proceeds automatically after authorized approval. Changes remain scoped and independently checked against the candidate that will be delivered. Completion requires the current ledger and final QA evidence to satisfy the approved gates. Unavailable environments and unresolved intent remain visible.

Keep the implementation simple, reuse supplied information, avoid unnecessary model calls and extensive regression campaigns, and prioritize working end-to-end behavior. Ordinary local decisions may be delegated explicitly. Remote actions, destructive changes and consequential ambiguity require their own authority. A generated test, a model claim, or a passing mock alone does not establish a live application effect.

The [status](implementation-status.md) records what has actually been demonstrated. The [roadmap](roadmap.md) records work still needed to establish the intended workflow.

The v0.3.9 architecture separates scope approval, environment provisioning
and measured execution readiness into resumable stages. The approved task
and acceptance graph governs progression and retains pending live obligations.

The three stages retain approved scope while recording current capability
evidence and the work affected by missing resources. Independent QA remains
responsible for measured candidate acceptance. Codex is the verified engine
scope for v0.3.9.

## Complex-project execution

Keep independently eligible work moving while a specific acceptance capability is unavailable. Retain the complete approved milestone and require current independent proof before promotion and release.

Bounded recovery and validated dependency-scoped check reuse should preserve the complete approved milestone and independent final judgment.
