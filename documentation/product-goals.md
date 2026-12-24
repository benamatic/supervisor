# Product goals

Supervisor is an intelligent AI development agency powered by Codex. A user should be able to clone it into an existing project, speak to the current session agent, and ask it to finish the full roadmap. The session already has context. The agency should gather missing information, plan, implement, independently verify and continue until the approved outcomes are complete or genuinely blocked.

## Responsibilities

| Owner | Intended responsibility | Implementation entry |
| --- | --- | --- |
| Session agent | Supply the objective, checkpoint, evidence, constraints and authority from the current conversation and project | [Onboarding](user-guide.md) |
| Intake | Collect missing consequential information and preserve the full milestone | `tools/adoption.py`, `tools/onboard.py` |
| Planner | Translate intent into the existing executable plan, dependencies and acceptance criteria | `tools/onboarding_plan.py`, `supervisor/approved_plan.py` |
| Engineering | Implement scoped assignments and repair confirmed failures | `supervisor/routed.py`, `supervisor/concurrent_engineers.py` |
| Independent QA | Choose meaningful observations, execute suitable checks and verify the actual candidate | `supervisor/qa_oversight.py`, `supervisor/native_qa/` |
| Python governance | Preserve approved objectives, constrain scope, track evidence and decide progression and completion | `supervisor/agency.py`, `supervisor/governance.py`, `supervisor/routed.py` |

These are responsibilities within one system. Some are implemented as Python orchestration and model phases rather than separate persistent agents.

## Definition of success

The full requested milestone retains its original requirements and acceptance outcomes. Eligible work proceeds automatically after authorized approval. Changes remain scoped and independently checked against the candidate that will be delivered. Completion requires the current ledger and final QA evidence to satisfy the approved gates. Unavailable environments and unresolved intent remain visible.

Keep the implementation simple, reuse supplied information, avoid unnecessary model calls and extensive regression campaigns, and prioritize working end-to-end behavior. Ordinary local decisions may be delegated explicitly. Remote actions, destructive changes and consequential ambiguity require their own authority. A generated test, a model claim, or a passing mock alone does not establish a live application effect.

The [roadmap](roadmap.md) describes directions for the product.
