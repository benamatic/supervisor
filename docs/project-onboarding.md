# Project onboarding

Use the [v0.4.0 workflow](../documentation/sprint-workflow.md) through the common local CLI or operator dashboard. The current session agent retains its project context and supplies the requested milestone, actual product source, original acceptance requirements, relevant existing plan and checkpoints, constraints, permissions and nonsecret references. Protect the user's project state, credentials, runtime and operator-owned contract records.

For a new or existing project, select a stable existing control anchor. Submit one conversational objective, optionally naming the project location as a local directory or canonical HTTPS GitHub repository URL. Intake investigates existing sources read-only. A new project may start without a location, in which case a managed source path is reserved. Source and control locations remain separate.

Reviewers select the supplied source, outcome and criterion IDs. Supervisor resolves the target for each criterion and checks the response against the exact draft. Short references expire after each agent request. They cannot approve a contract. The host retains the full digests for review history, evidence verification and exact owner approval.

The direct session command uses the same reviewed intake boundary as the local service.

```powershell
python -B tools/supervisor.py onboard --workspace CONTROL --name "My project" --objective "Complete the requested milestone" --location PRODUCT --spec SPEC --acceptance-matrix MATRIX --handoff HANDOFF
```

Supply actual paths for optional inputs and omit those which do not apply. Use repeatable `--reference PATH_OR_HTTPS_URL` and `--attachment PATH` for relevant nonsecret context. If a compatible approved v2 project already exists, inspect the original contract, profile, checkpoint and unresolved criteria and resume it rather than starting another intake.

Reconcile the exact JSON revision and HTML review against the full objective and original requirements. Resolve semantic and authority gaps from the available project evidence first. For consequential owner input, use `onboard --workspace CONTROL --intake-id ID --reviewed-sha256 HASH --clarification TEXT` to correct the current revision. Include the current hash when correcting an available review and use the fresh hash after revision.

Explicit approval is required. `--runtime-profile PROFILE` supplies an operator-owned compatible reviewed runtime configuration when needed. Use the verified selected Windows or Linux native resources when an approved criterion requires native desktop observation. Ordinary local command acceptance can use an applicable local worker without launching a guest.

```powershell
python -B tools/supervisor.py onboard --workspace CONTROL --intake-id ID --approve HASH
```

New reviews approve requirements and criteria. Engineering plans after approval and Supervisor validates coverage before dispatch. Earlier approvals retain their original sprint graph. Inspect `onboard --workspace CONTROL --stage-status` or local service status. Use the normal service and uncapped resume or the printed direct profile for continuous execution. Keep the original milestone and checkpoint identity, and stop on user direction, verified completion or a genuine blocked operation.

Legacy mode-specific onboarding and task compilation belong to the compatible [pinned v0.3.13 guide](https://github.com/benamatic/supervisor/blob/v0.3.13/docs/project-onboarding.md). Continue a legacy project with that release or review an explicit `migrate-v03` conversion of its quiescent profile. Historical acceptance obligations remain authoritative.
