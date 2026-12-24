# Module reference

Choose a component for its source-linked signatures, call relationships and explicit error types.

- [Coordinator and shared modules](core-modules.md)
- [Native QA modules](native-modules.md)
- [Onboarding and operator tools](tools-modules.md)
- [Tests and fixtures](tests.md)

## Main call paths

Onboarding flows from `onboard.select_workspace` through `adoption.run` and `onboarding_plan.propose` to `approved_plan.render`, `prepare.main` and `agency.main`. The delegated launch calls `serve`.

Execution flows from `agency.main` through ownership and `run_agency` to the routed worker. `routed` selects work and synchronizes the ledger. `project_runner` and native integration produce evidence. `qa_oversight` and `qa_coverage` bind final review to the current checkpoint. Promotion and lifecycle writes remain coordinator-owned.
