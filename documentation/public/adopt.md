# Adopt a project

Give the session the complete milestone, acceptance criteria and relevant project documents. Ask it to inspect existing work and retain unresolved requirements. A prepared plan needs approval or explicit delegation before engineering starts.

Keep the product source separate from Supervisor's control state. The nested Supervisor checkout is excluded from the product inventory. For a separate product folder use the documented source and workspace options.

See [commands and state](commands.md) for durable records and [governance](governance.md) for the approval boundary.

## Start a new project

Provide the full specification and acceptance matrix to the session. From the
folder where you want to keep the control workspace, submit a brief with
`submit --mode brief --objective TEXT --spec PATH`. Add
`--acceptance-matrix PATH` when available. Use `--delegate` only if local
execution is authorized, and `--prepare-only` to stop after preparation.
The brief workflow creates its product under the control workspace.

## Connect the coding session

Ask the session to inspect `status --json` from the folder where the service
is running. Give it the full objective and relevant document paths. It can
submit the request, inspect the returned job and ask you for consequential
decisions. Review the plan hash before manual approval.

Discovery can be approved before a required toolchain exists. The reviewed
contract retains the task and acceptance relationships. The resource plan
records the pinned command and runtime selections and the operations needed to
prepare them. Status and readiness-only continuation preserve compatible
completed work. Explicit container, database, network-service and mobile
capabilities require a matching operator-bound observed resource; unavailable
resources remain visible on the dependent assignments.
