# Examples and artifacts

## Fixtures

| Path | Purpose |
| --- | --- |
| `examples/calculator/source/calc.py` | Deliberately incorrect addition implementation used by the disposable demo. |
| `examples/calculator/source/test_calc.py` | Regression assertion for the calculator. |
| `examples/calculator/tasks.json` | Bounded task contract for the demo. Preparation copies it into a fresh workspace. |
| `examples/adoption/reading-list/` | Small existing Python library, its test and a roadmap for removal behavior. The README is the intake brief. |
| `examples/onboarding/plan.json` | Tally example of requirements, task mappings and restricted protected assertions. |
| `examples/native-qa/commands.json` | Illustrative command, dependency and native web configuration. Placeholder image identities require replacement with authorized pinned resources. |
| `examples/native-qa/mac-build.sb` | Starting sandbox profile for operator review on an enrolled Mac. The build process substitutes the workspace and pins the reviewed file. |
| `examples/unified-qa/index.html` | Browser playback cancellation fixture. |
| `examples/unified-qa/playback.js` | Shared playback state used by browser and component checks. |

Use the [getting started guide](../getting-started.md) for a disposable calculator run. For adoption, provide the reading-list directory as source and its README as specification, with a separate control workspace. Copy fixtures before experimenting when their original contents must remain unchanged.

## Generated workspace

Onboarding creates `agency/KICKOFF.md`, discovery and onboarding records, planning progress, the reviewed plan and, when applicable, a delegated approval record. Compilation produces the `compiled` inventory, requirements, tasks, checks and protected suite. Preparation creates `agency/profile/project.json`, pinned runtime and suite manifests, and state on execution.

The state directory contains `state.json`, `requirements.json`, `lifecycle.sqlite`, and per-cycle directories under `runs/`. A cycle may contain a stage, task contract, role output, command logs, candidate evidence and promotion journals. Some disposable stage content is eligible for retention pruning. Evidence remains bound to its original cycle. Native QA stores additional leases, receipts and artifacts beneath its state area.

These files are produced by the coordinator and operator tools. Preserve them for recovery and audit. Treat logs and product copies as private. Do not commit runtime installations, credentials, private certificates or guest disks.
