# Repository file reference

Reference for public documentation and supported source paths. Update it when adding or moving files.

Generated runtime state, private records, and credentials belong in operator-managed storage.

## Contents

- [Repository root and CI](#repository-root-and-ci)
- [Supplementary guides](#supplementary-guides)
- [Canonical documentation](#canonical-documentation)
- [Examples](#examples)
- [Coordinator and configuration](#coordinator-and-configuration)
- [Dashboard assets](#dashboard-assets)
- [Native QA](#native-qa)
- [Schemas](#schemas)
- [Prompts](#prompts)
- [Tests and fixtures](#tests-and-fixtures)
- [Operator tools](#operator-tools)

## Repository root and CI

| File | Purpose | Reference |
| --- | --- | --- |
| [`.gitattributes`](../../.gitattributes) | Git text and line-ending conventions. | [Details](../README.md) |
| [`.github/workflows/regression.yml`](../../.github/workflows/regression.yml) | Windows and portable CI selections, with full Windows suite on manual dispatch. | [Details](../development.md) |
| [`.gitignore`](../../.gitignore) | Excludes caches, credentials, runtime and state artifacts. | [Details](../README.md) |
| [`AGENTS.md`](../../AGENTS.md) | Coding-agent guidance, onboarding rules and focused testing preference. | [Details](../development.md) |
| [`LICENSE`](../../LICENSE) | MIT license for the project. | [Details](../README.md) |
| [`NOTICE.md`](../../NOTICE.md) | Dependency and distribution notices. | [Details](../README.md) |
| [`README.md`](../../README.md) | GitHub introduction and documentation entry point. | [Details](../README.md) |

## Supplementary guides

| File | Purpose | Reference |
| --- | --- | --- |
| [`docs/native-qa.md`](../../docs/native-qa.md) | Detailed native provider setup and operation. | [Details](../native-qa.md) |
| [`docs/project-onboarding.md`](../../docs/project-onboarding.md) | Existing-project intake, approval and execution. | [Details](intake.md) |

## Canonical documentation

| File | Purpose | Reference |
| --- | --- | --- |
| [`documentation/README.md`](../README.md) | Supervisor documentation. | [Details](../README.md) |
| [`documentation/architecture.md`](../architecture.md) | Architecture. | [Details](../architecture.md) |
| [`documentation/development.md`](../development.md) | Development. | [Details](../development.md) |
| [`documentation/getting-started.md`](../getting-started.md) | Getting started. | [Details](../getting-started.md) |
| [`documentation/native-qa.md`](../native-qa.md) | Native QA. | [Details](../native-qa.md) |
| [`documentation/operations.md`](../operations.md) | Operations and recovery. | [Details](../operations.md) |
| [`documentation/product-goals.md`](../product-goals.md) | Product goals. | [Details](../product-goals.md) |
| [`documentation/reference/agents.md`](agents.md) | Agents and prompts. | [Details](agents.md) |
| [`documentation/reference/cli.md`](cli.md) | Command reference. | [Details](cli.md) |
| [`documentation/reference/contracts.md`](contracts.md) | Configuration and contracts. | [Details](contracts.md) |
| [`documentation/reference/core-modules.md`](core-modules.md) | Coordinator and shared modules. | [Details](core-modules.md) |
| [`documentation/reference/dashboard.md`](dashboard.md) | Dashboard and HTTP API. | [Details](dashboard.md) |
| [`documentation/reference/examples.md`](examples.md) | Examples and artifacts. | [Details](examples.md) |
| [`documentation/reference/execution.md`](execution.md) | Execution and evidence. | [Details](execution.md) |
| [`documentation/reference/files.md`](files.md) | This repository inventory and navigation reference. | [Details](files.md) |
| [`documentation/reference/intake.md`](intake.md) | Intake and planning internals. | [Details](intake.md) |
| [`documentation/reference/modules.md`](modules.md) | Module reference. | [Details](modules.md) |
| [`documentation/reference/native-contracts.md`](native-contracts.md) | Native configuration and actions. | [Details](native-contracts.md) |
| [`documentation/reference/native-modules.md`](native-modules.md) | Native QA modules. | [Details](native-modules.md) |
| [`documentation/reference/schema-fields.md`](schema-fields.md) | Schema field reference. | [Details](schema-fields.md) |
| [`documentation/reference/tests.md`](tests.md) | Tests and fixtures. | [Details](tests.md) |
| [`documentation/reference/tools-modules.md`](tools-modules.md) | Onboarding and operator tools. | [Details](tools-modules.md) |
| [`documentation/roadmap.md`](../roadmap.md) | Prioritized roadmap. | [Details](../roadmap.md) |
| [`documentation/technology-stack.md`](../technology-stack.md) | Runtime dependencies and provider technologies. | [Details](../technology-stack.md) |
| [`documentation/user-guide.md`](../user-guide.md) | Project workflows. | [Details](../user-guide.md) |

## Examples

| File | Purpose | Reference |
| --- | --- | --- |
| [`examples/adoption/reading-list/README.md`](../../examples/adoption/reading-list/README.md) | Fixture brief for an offline reading list with removal still requested. | [Details](examples.md) |
| [`examples/adoption/reading-list/reading_list.py`](../../examples/adoption/reading-list/reading_list.py) | Insertion-ordered reading list baseline. | [Details](examples.md) |
| [`examples/adoption/reading-list/test_reading_list.py`](../../examples/adoption/reading-list/test_reading_list.py) | Baseline add and list test. | [Details](examples.md) |
| [`examples/calculator/source/calc.py`](../../examples/calculator/source/calc.py) | Deliberately incorrect addition for the demo. | [Details](examples.md) |
| [`examples/calculator/source/test_calc.py`](../../examples/calculator/source/test_calc.py) | Calculator regression assertion. | [Details](examples.md) |
| [`examples/calculator/tasks.json`](../../examples/calculator/tasks.json) | Bounded calculator repair task. | [Details](examples.md) |
| [`examples/native-qa/commands.json`](../../examples/native-qa/commands.json) | Illustrative pinned-command and native QA configuration with placeholders. | [Details](examples.md) |
| [`examples/native-qa/mac-build.sb`](../../examples/native-qa/mac-build.sb) | Sandbox profile starting point for an operator-reviewed Apple build. | [Details](examples.md) |
| [`examples/onboarding/plan.json`](../../examples/onboarding/plan.json) | Complete illustrative tally plan with protected check. | [Details](examples.md) |
| [`examples/unified-qa/index.html`](../../examples/unified-qa/index.html) | Browser cancellation fixture using playback state. | [Details](examples.md) |
| [`examples/unified-qa/playback.js`](../../examples/unified-qa/playback.js) | Playback state shared by browser and component tests. | [Details](examples.md) |

## Coordinator and configuration

| File | Purpose | Reference |
| --- | --- | --- |
| [`supervisor/adapter.py`](../../supervisor/adapter.py) | Inventories Git or fixture files, hashes the source tree and supplies task packets without importing product code. | [Details](core-modules.md#supervisor-adapter-py) |
| [`supervisor/agency.py`](../../supervisor/agency.py) | Foreground coordinator. Loads profiles, owns locks and control signals, invokes role phases, runs checks, journals promotion and drives polling and reconciliation. | [Details](core-modules.md#supervisor-agency-py) |
| [`supervisor/agent_settings.py`](../../supervisor/agent_settings.py) | Loads and validates operator model presets beside the profile; resolves area overrides for each invocation. | [Details](core-modules.md#supervisor-agent-settings-py) |
| [`supervisor/approved_plan.py`](../../supervisor/approved_plan.py) | Compiles the reviewed plan to deterministic files and verifies exact bytes, task mappings, protected checks and delegated approval. | [Details](core-modules.md#supervisor-approved-plan-py) |
| [`supervisor/baseline_observation.py`](../../supervisor/baseline_observation.py) | Records supported unittest baseline identities and distinguishes known failures from new regressions. | [Details](core-modules.md#supervisor-baseline-observation-py) |
| [`supervisor/canonical_refresh.py`](../../supervisor/canonical_refresh.py) | Revalidates delivered requirements against the current canonical source when proof has become stale. | [Details](core-modules.md#supervisor-canonical-refresh-py) |
| [`supervisor/change_qa.py`](../../supervisor/change_qa.py) | Selects affected protected checks and validates carried proof, dependency boundaries and diagnostic replay bindings. | [Details](core-modules.md#supervisor-change-qa-py) |
| [`supervisor/check_artifacts.py`](../../supervisor/check_artifacts.py) | Validates declared check outputs and transfers only verified producer artifacts to later check workers. | [Details](core-modules.md#supervisor-check-artifacts-py) |
| [`supervisor/codex_access.py`](../../supervisor/codex_access.py) | Constructs sandboxed Codex commands and validates the provenance of review and command evidence. | [Details](core-modules.md#supervisor-codex-access-py) |
| [`supervisor/concurrent_engineers.py`](../../supervisor/concurrent_engineers.py) | Prepares up to two independent engineering proposals and transfers completed proposals into serial verification. | [Details](core-modules.md#supervisor-concurrent-engineers-py) |
| [`supervisor/config/project.example.json`](../../supervisor/config/project.example.json) | Disabled example profile with placeholder runtime and suite pins. | [Details](contracts.md) |
| [`supervisor/dashboard.py`](../../supervisor/dashboard.py) | Serves allowlisted static assets and local JSON endpoints, including revision-checked settings updates. | [Details](core-modules.md#supervisor-dashboard-py) |
| [`supervisor/dashboard_data.py`](../../supervisor/dashboard_data.py) | Projects state, ledger, lifecycle events and retained evidence into bounded cached dashboard views. | [Details](core-modules.md#supervisor-dashboard-data-py) |
| [`supervisor/demo_deployment.py`](../../supervisor/demo_deployment.py) | Verifies and activates immutable local demo releases with rollback on failed activation. | [Details](core-modules.md#supervisor-demo-deployment-py) |
| [`supervisor/evaluation.py`](../../supervisor/evaluation.py) | Exercises deterministic policy gates against deliberately faulty scenarios and compares candidate policy results. | [Details](core-modules.md#supervisor-evaluation-py) |
| [`supervisor/evaluation/scenarios.json`](../../supervisor/evaluation/scenarios.json) | Repository support artifact. | [Details](../README.md) |
| [`supervisor/github_issues.py`](../../supervisor/github_issues.py) | Reads mapped GitHub issues, binds reviewed revisions and monitors active assignments for changed or unavailable issues. | [Details](core-modules.md#supervisor-github-issues-py) |
| [`supervisor/governance.py`](../../supervisor/governance.py) | Owns atomic state writes, SQLite lifecycle events, contract identities, transition checks and budget accounting. | [Details](core-modules.md#supervisor-governance-py) |
| [`supervisor/inventory.py`](../../supervisor/inventory.py) | Hashes files and verifies plain trees and pinned inventories; measures copy and hashing resource counters. | [Details](core-modules.md#supervisor-inventory-py) |
| [`supervisor/isolated_worker.py`](../../supervisor/isolated_worker.py) | Creates Windows AppContainer boundaries and owned job processes; records and reconciles temporary grants. | [Details](core-modules.md#supervisor-isolated-worker-py) |
| [`supervisor/migrate_state.py`](../../supervisor/migrate_state.py) | Copies and validates a quiescent state checkpoint for migration while preserving the prior state. | [Details](core-modules.md#supervisor-migrate-state-py) |
| [`supervisor/policy_evolution.py`](../../supervisor/policy_evolution.py) | Package initialization. | [Details](core-modules.md#supervisor-policy-evolution-py) |
| [`supervisor/project_runner.py`](../../supervisor/project_runner.py) | Validates project profiles and executes checks in disposable copies with pinned runtimes and trusted protected assertions. | [Details](core-modules.md#supervisor-project-runner-py) |
| [`supervisor/protected_assertions.py`](../../supervisor/protected_assertions.py) | Parses a restricted unittest assertion grammar and evaluates literal assertions against isolated candidate command results. | [Details](core-modules.md#supervisor-protected-assertions-py) |
| [`supervisor/protected_blackbox.py`](../../supervisor/protected_blackbox.py) | Runs approved protected test identities in the trusted host, recording candidate calls and assertion outcomes. | [Details](core-modules.md#supervisor-protected-blackbox-py) |
| [`supervisor/qa_coverage.py`](../../supervisor/qa_coverage.py) | Builds and validates the final criterion-level evidence index, including native receipts. | [Details](core-modules.md#supervisor-qa-coverage-py) |
| [`supervisor/qa_oversight.py`](../../supervisor/qa_oversight.py) | Schedules independent audits, triages reproduced findings and checks the release binding against current evidence. | [Details](core-modules.md#supervisor-qa-oversight-py) |
| [`supervisor/retention.py`](../../supervisor/retention.py) | Prunes eligible disposable stage content according to retention policy while retaining evidence and unsafe-to-remove boundaries. | [Details](core-modules.md#supervisor-retention-py) |
| [`supervisor/routed.py`](../../supervisor/routed.py) | Selects integration and break-fix tasks, synchronizes requirement revisions, admits reproduced repairs and runs routed cycles. | [Details](core-modules.md#supervisor-routed-py) |
| [`supervisor/runner.py`](../../supervisor/runner.py) | Owns process trees, deadlines, cancellation and output capture for invoked commands. | [Details](core-modules.md#supervisor-runner-py) |
| [`supervisor/unittest_observation.py`](../../supervisor/unittest_observation.py) | Parses verbose unittest results and checks that previously passing identities remain passing. | [Details](core-modules.md#supervisor-unittest-observation-py) |
| [`supervisor/verification.py`](../../supervisor/verification.py) | Validates verification fidelity metadata and decides when native journeys need fresh execution. | [Details](core-modules.md#supervisor-verification-py) |

## Dashboard assets

| File | Purpose | Reference |
| --- | --- | --- |
| [`supervisor/dashboard_static/dashboard.css`](../../supervisor/dashboard_static/dashboard.css) | Responsive dashboard styling and visual states. | [Details](dashboard.md) |
| [`supervisor/dashboard_static/dashboard.js`](../../supervisor/dashboard_static/dashboard.js) | Dashboard rendering, polling, navigation and settings updates. | [Details](dashboard.md) |
| [`supervisor/dashboard_static/index.html`](../../supervisor/dashboard_static/index.html) | Dashboard sections and accessible controls served by the local HTTP server. | [Details](dashboard.md) |

## Native QA

| File | Purpose | Reference |
| --- | --- | --- |
| [`supervisor/native_qa/.dockerignore`](../../supervisor/native_qa/.dockerignore) | Excludes irrelevant files from the browser image build context. | [Details](native-contracts.md) |
| [`supervisor/native_qa/Dockerfile.browser`](../../supervisor/native_qa/Dockerfile.browser) | Pinned Playwright browser image and runner entry point. | [Details](native-contracts.md) |
| [`supervisor/native_qa/__init__.py`](../../supervisor/native_qa/__init__.py) | Package initialization. | [Details](native-modules.md#supervisor-native-qa-init-py) |
| [`supervisor/native_qa/appium/package-lock.json`](../../supervisor/native_qa/appium/package-lock.json) | Generated npm dependency resolution and integrity lock for Appium installation. | [Details](native-contracts.md) |
| [`supervisor/native_qa/appium/package.json`](../../supervisor/native_qa/appium/package.json) | Pinned Appium and mobile driver dependency declarations. | [Details](native-contracts.md) |
| [`supervisor/native_qa/atspi.py`](../../supervisor/native_qa/atspi.py) | Executes Linux accessibility actions using the guest desktop accessibility interface. | [Details](native-modules.md#supervisor-native-qa-atspi-py) |
| [`supervisor/native_qa/browser_runner.py`](../../supervisor/native_qa/browser_runner.py) | Serves bounded browser actions using Playwright inside the browser environment. | [Details](native-modules.md#supervisor-native-qa-browser-runner-py) |
| [`supervisor/native_qa/build.py`](../../supervisor/native_qa/build.py) | Resolves candidate build recipes and caches build receipts; static builds package inventoried assets without candidate execution. | [Details](native-modules.md#supervisor-native-qa-build-py) |
| [`supervisor/native_qa/contracts.py`](../../supervisor/native_qa/contracts.py) | Validates native action, identity, digest and observation formats before providers consume them. | [Details](native-modules.md#supervisor-native-qa-contracts-py) |
| [`supervisor/native_qa/desktop_node.py`](../../supervisor/native_qa/desktop_node.py) | Runs desktop application actions and lifecycle operations on an enrolled native node. | [Details](native-modules.md#supervisor-native-qa-desktop-node-py) |
| [`supervisor/native_qa/enrollment.py`](../../supervisor/native_qa/enrollment.py) | Validates app identities, creates enrollment certificates and prepares Android fixture and node setup. | [Details](native-modules.md#supervisor-native-qa-enrollment-py) |
| [`supervisor/native_qa/guest_build.py`](../../supervisor/native_qa/guest_build.py) | Executes reviewed build recipes inside a disposable guest and verifies transferred build outputs. | [Details](native-modules.md#supervisor-native-qa-guest-build-py) |
| [`supervisor/native_qa/guest_jobs.py`](../../supervisor/native_qa/guest_jobs.py) | Validates bounded guest jobs and recomputes verdicts from authenticated runner observations. | [Details](native-modules.md#supervisor-native-qa-guest-jobs-py) |
| [`supervisor/native_qa/guest_test.py`](../../supervisor/native_qa/guest_test.py) | Executes reviewed observer jobs in an owned desktop guest and returns bound receipts. | [Details](native-modules.md#supervisor-native-qa-guest-test-py) |
| [`supervisor/native_qa/integration.py`](../../supervisor/native_qa/integration.py) | Connects approved native checks to builds, providers, diagnostics, finding admission and release verification. | [Details](native-modules.md#supervisor-native-qa-integration-py) |
| [`supervisor/native_qa/local_web.py`](../../supervisor/native_qa/local_web.py) | Runs static web browser workers against isolated inventoried assets and manages local leases. | [Details](native-modules.md#supervisor-native-qa-local-web-py) |
| [`supervisor/native_qa/locking.py`](../../supervisor/native_qa/locking.py) | Provides OS-level nonblocking locks for native lease ownership. | [Details](native-modules.md#supervisor-native-qa-locking-py) |
| [`supervisor/native_qa/mac_build.py`](../../supervisor/native_qa/mac_build.py) | Builds candidate source on an authorized Apple host and packages the resulting application. | [Details](native-modules.md#supervisor-native-qa-mac-build-py) |
| [`supervisor/native_qa/manager.py`](../../supervisor/native_qa/manager.py) | Persists native attempts and leases, enforces limits, executes provider actions and verifies latest matching receipts. | [Details](native-modules.md#supervisor-native-qa-manager-py) |
| [`supervisor/native_qa/manifest.json`](../../supervisor/native_qa/manifest.json) | Pinned native tool versions, archive hashes and platform prerequisites for setup. | [Details](native-contracts.md) |
| [`supervisor/native_qa/mobile_node.py`](../../supervisor/native_qa/mobile_node.py) | Implements Android emulator and iOS simulator lifecycle and actions through ADB or simulator tooling. | [Details](native-modules.md#supervisor-native-qa-mobile-node-py) |
| [`supervisor/native_qa/node_server.py`](../../supervisor/native_qa/node_server.py) | Exposes authenticated native node operations and recovers owned leases. | [Details](native-modules.md#supervisor-native-qa-node-server-py) |
| [`supervisor/native_qa/qemu.py`](../../supervisor/native_qa/qemu.py) | Discovers QEMU tools, launches disposable guests and controls them through QMP. | [Details](native-modules.md#supervisor-native-qa-qemu-py) |
| [`supervisor/native_qa/remote.py`](../../supervisor/native_qa/remote.py) | Implements the authenticated TLS client for enrolled native nodes. | [Details](native-modules.md#supervisor-native-qa-remote-py) |
| [`supervisor/native_qa/requirements-browser.txt`](../../supervisor/native_qa/requirements-browser.txt) | Hash-pinned Python browser dependencies used in the browser image. | [Details](native-contracts.md) |
| [`supervisor/native_qa/setup.py`](../../supervisor/native_qa/setup.py) | Provides native setup diagnostics, authorized installation and smoke checks for registered capabilities. | [Details](native-modules.md#supervisor-native-qa-setup-py) |
| [`supervisor/native_qa/uia.ps1`](../../supervisor/native_qa/uia.ps1) | Windows UI Automation action bridge for the desktop node. | [Details](native-contracts.md) |
| [`supervisor/native_qa/vm.py`](../../supervisor/native_qa/vm.py) | Owns disposable VM boot, action forwarding, readiness and cleanup; BuildVM supports build-only guests. | [Details](native-modules.md#supervisor-native-qa-vm-py) |
| [`supervisor/native_qa/web.py`](../../supervisor/native_qa/web.py) | Implements container web deployment, actions, reset and cleanup through Compose. | [Details](native-modules.md#supervisor-native-qa-web-py) |

## Schemas

| File | Purpose | Reference |
| --- | --- | --- |
| [`supervisor/schemas/engineer.json`](../../supervisor/schemas/engineer.json) | Engineer structured model response. | [Details](schema-fields.md) |
| [`supervisor/schemas/lifecycle-event.schema.json`](../../supervisor/schemas/lifecycle-event.schema.json) | Supervisor lifecycle event version 1. | [Details](schema-fields.md) |
| [`supervisor/schemas/oversight_qa.json`](../../supervisor/schemas/oversight_qa.json) | Oversight qa structured model response. | [Details](schema-fields.md) |
| [`supervisor/schemas/plan.json`](../../supervisor/schemas/plan.json) | Plan structured model response. | [Details](schema-fields.md) |
| [`supervisor/schemas/policy_critic.json`](../../supervisor/schemas/policy_critic.json) | Policy critic structured model response. | [Details](schema-fields.md) |
| [`supervisor/schemas/policy_propose.json`](../../supervisor/schemas/policy_propose.json) | Policy propose structured model response. | [Details](schema-fields.md) |
| [`supervisor/schemas/preflight.json`](../../supervisor/schemas/preflight.json) | Preflight structured model response. | [Details](schema-fields.md) |
| [`supervisor/schemas/qa.json`](../../supervisor/schemas/qa.json) | Qa structured model response. | [Details](schema-fields.md) |
| [`supervisor/schemas/repair.json`](../../supervisor/schemas/repair.json) | Repair structured model response. | [Details](schema-fields.md) |
| [`supervisor/schemas/requirements-ledger.schema.json`](../../supervisor/schemas/requirements-ledger.schema.json) | Supervisor requirements ledger version 2. | [Details](schema-fields.md) |
| [`supervisor/schemas/research.json`](../../supervisor/schemas/research.json) | Research structured model response. | [Details](schema-fields.md) |
| [`supervisor/schemas/review.json`](../../supervisor/schemas/review.json) | Review structured model response. | [Details](schema-fields.md) |
| [`supervisor/schemas/routed_qa.json`](../../supervisor/schemas/routed_qa.json) | Routed qa structured model response. | [Details](schema-fields.md) |
| [`supervisor/schemas/state.schema.json`](../../supervisor/schemas/state.schema.json) | Supervisor state version 1. | [Details](schema-fields.md) |
| [`supervisor/schemas/synthesize.json`](../../supervisor/schemas/synthesize.json) | Synthesize structured model response. | [Details](schema-fields.md) |
| [`supervisor/schemas/task-contract.schema.json`](../../supervisor/schemas/task-contract.schema.json) | Supervisor task contract version 1. | [Details](schema-fields.md) |
| [`supervisor/schemas/verify.json`](../../supervisor/schemas/verify.json) | Verify structured model response. | [Details](schema-fields.md) |

## Prompts

| File | Purpose | Reference |
| --- | --- | --- |
| [`supervisor/templates/break-fix.txt`](../../supervisor/templates/break-fix.txt) | Scoped defect repair prompt for the corresponding model phase. | [Details](agents.md) |
| [`supervisor/templates/close.txt`](../../supervisor/templates/close.txt) | Final evidence review prompt for the corresponding model phase. | [Details](agents.md) |
| [`supervisor/templates/integrate.txt`](../../supervisor/templates/integrate.txt) | Candidate validation admission prompt for the corresponding model phase. | [Details](agents.md) |
| [`supervisor/templates/integration.txt`](../../supervisor/templates/integration.txt) | Feature implementation prompt for the corresponding model phase. | [Details](agents.md) |
| [`supervisor/templates/oversight_qa.txt`](../../supervisor/templates/oversight_qa.txt) | Independent checkpoint and criterion review prompt for the corresponding model phase. | [Details](agents.md) |
| [`supervisor/templates/guest-qa.md`](../../supervisor/templates/guest-qa.md) | Platform-neutral live QA selection and recovery guide. | [Details](../native-qa.md#desktop-acceptance-in-simplified-adoption) |
| [`supervisor/templates/linux-guest-qa.md`](../../supervisor/templates/linux-guest-qa.md) | Linux provider launch and inspection notes. | [Details](../native-qa.md#desktop-acceptance-in-simplified-adoption) |
| [`supervisor/templates/plan.txt`](../../supervisor/templates/plan.txt) | Legacy task selection prompt for the corresponding model phase. | [Details](agents.md) |
| [`supervisor/templates/policy_critic.txt`](../../supervisor/templates/policy_critic.txt) | Independent policy assessment prompt for the corresponding model phase. | [Details](agents.md) |
| [`supervisor/templates/policy_propose.txt`](../../supervisor/templates/policy_propose.txt) | Bounded policy proposal prompt for the corresponding model phase. | [Details](agents.md) |
| [`supervisor/templates/preflight.txt`](../../supervisor/templates/preflight.txt) | Code and safety review prompt for the corresponding model phase. | [Details](agents.md) |
| [`supervisor/templates/qa.txt`](../../supervisor/templates/qa.txt) | Candidate testing review prompt for the corresponding model phase. | [Details](agents.md) |
| [`supervisor/templates/repair.txt`](../../supervisor/templates/repair.txt) | Finding-specific repair prompt for the corresponding model phase. | [Details](agents.md) |
| [`supervisor/templates/research.txt`](../../supervisor/templates/research.txt) | Reference investigation prompt for the corresponding model phase. | [Details](agents.md) |
| [`supervisor/templates/review.txt`](../../supervisor/templates/review.txt) | Independent investigation prompt for the corresponding model phase. | [Details](agents.md) |
| [`supervisor/templates/routed_qa.txt`](../../supervisor/templates/routed_qa.txt) | Routed candidate QA prompt for the corresponding model phase. | [Details](agents.md) |
| [`supervisor/templates/synthesize.txt`](../../supervisor/templates/synthesize.txt) | Finding and research synthesis prompt for the corresponding model phase. | [Details](agents.md) |
| [`supervisor/templates/verify.txt`](../../supervisor/templates/verify.txt) | Repair verification prompt for the corresponding model phase. | [Details](agents.md) |

## Tests and fixtures

| File | Purpose | Reference |
| --- | --- | --- |
| [`supervisor/tests/check_unified_replay_fixture.py`](../../supervisor/tests/check_unified_replay_fixture.py) | Exercises replay and unavailable boundaries for the unified QA fixture. | [Details](tests.md#supervisor-tests-check-unified-replay-fixture-py) |
| [`supervisor/tests/fake_codex.py`](../../supervisor/tests/fake_codex.py) | Deterministic Codex process double for orchestration tests. | [Details](tests.md#supervisor-tests-fake-codex-py) |
| [`supervisor/tests/fixture.py`](../../supervisor/tests/fixture.py) | Creates temporary project profiles and calculator fixtures. | [Details](tests.md#supervisor-tests-fixture-py) |
| [`supervisor/tests/test_adoption.py`](../../supervisor/tests/test_adoption.py) | Focused tests for adoption. | [Details](tests.md#supervisor-tests-test-adoption-py) |
| [`supervisor/tests/test_agency_integration.py`](../../supervisor/tests/test_agency_integration.py) | Focused tests for agency integration. | [Details](tests.md#supervisor-tests-test-agency-integration-py) |
| [`supervisor/tests/test_atomic_job.py`](../../supervisor/tests/test_atomic_job.py) | Focused tests for atomic job. | [Details](tests.md#supervisor-tests-test-atomic-job-py) |
| [`supervisor/tests/test_change_qa.py`](../../supervisor/tests/test_change_qa.py) | Focused tests for change qa. | [Details](tests.md#supervisor-tests-test-change-qa-py) |
| [`supervisor/tests/test_check_artifacts.py`](../../supervisor/tests/test_check_artifacts.py) | Focused tests for check artifacts. | [Details](tests.md#supervisor-tests-test-check-artifacts-py) |
| [`supervisor/tests/test_dashboard.py`](../../supervisor/tests/test_dashboard.py) | Focused tests for dashboard. | [Details](tests.md#supervisor-tests-test-dashboard-py) |
| [`supervisor/tests/test_demo_deployment.py`](../../supervisor/tests/test_demo_deployment.py) | Focused tests for demo deployment. | [Details](tests.md#supervisor-tests-test-demo-deployment-py) |
| [`supervisor/tests/test_efficiency.py`](../../supervisor/tests/test_efficiency.py) | Focused tests for efficiency. | [Details](tests.md#supervisor-tests-test-efficiency-py) |
| [`supervisor/tests/test_efficiency_regressions.py`](../../supervisor/tests/test_efficiency_regressions.py) | Focused tests for efficiency regressions. | [Details](tests.md#supervisor-tests-test-efficiency-regressions-py) |
| [`supervisor/tests/test_event_stream.py`](../../supervisor/tests/test_event_stream.py) | Focused tests for event stream. | [Details](tests.md#supervisor-tests-test-event-stream-py) |
| [`supervisor/tests/test_final_corrections.py`](../../supervisor/tests/test_final_corrections.py) | Focused tests for final corrections. | [Details](tests.md#supervisor-tests-test-final-corrections-py) |
| [`supervisor/tests/test_github_issues.py`](../../supervisor/tests/test_github_issues.py) | Focused tests for github issues. | [Details](tests.md#supervisor-tests-test-github-issues-py) |
| [`supervisor/tests/test_governance.py`](../../supervisor/tests/test_governance.py) | Focused tests for governance. | [Details](tests.md#supervisor-tests-test-governance-py) |
| [`supervisor/tests/test_guest_jobs.py`](../../supervisor/tests/test_guest_jobs.py) | Focused tests for guest jobs. | [Details](tests.md#supervisor-tests-test-guest-jobs-py) |
| [`supervisor/tests/test_intelligent_project.py`](../../supervisor/tests/test_intelligent_project.py) | Focused tests for intelligent project. | [Details](tests.md#supervisor-tests-test-intelligent-project-py) |
| [`supervisor/tests/test_native_coverage.py`](../../supervisor/tests/test_native_coverage.py) | Focused tests for native coverage. | [Details](tests.md#supervisor-tests-test-native-coverage-py) |
| [`supervisor/tests/test_native_qa.py`](../../supervisor/tests/test_native_qa.py) | Focused tests for native qa. | [Details](tests.md#supervisor-tests-test-native-qa-py) |
| [`supervisor/tests/test_onboarding.py`](../../supervisor/tests/test_onboarding.py) | Focused tests for onboarding. | [Details](tests.md#supervisor-tests-test-onboarding-py) |
| [`supervisor/tests/test_onboarding_planner.py`](../../supervisor/tests/test_onboarding_planner.py) | Focused tests for onboarding planner. | [Details](tests.md#supervisor-tests-test-onboarding-planner-py) |
| [`supervisor/tests/test_packaging.py`](../../supervisor/tests/test_packaging.py) | Focused tests for packaging. | [Details](tests.md#supervisor-tests-test-packaging-py) |
| [`supervisor/tests/test_policy_evolution.py`](../../supervisor/tests/test_policy_evolution.py) | Focused tests for policy evolution. | [Details](tests.md#supervisor-tests-test-policy-evolution-py) |
| [`supervisor/tests/test_promotion.py`](../../supervisor/tests/test_promotion.py) | Focused tests for promotion. | [Details](tests.md#supervisor-tests-test-promotion-py) |
| [`supervisor/tests/test_protected_blackbox.py`](../../supervisor/tests/test_protected_blackbox.py) | Focused tests for protected blackbox. | [Details](tests.md#supervisor-tests-test-protected-blackbox-py) |
| [`supervisor/tests/test_qa_evidence.py`](../../supervisor/tests/test_qa_evidence.py) | Focused tests for qa evidence. | [Details](tests.md#supervisor-tests-test-qa-evidence-py) |
| [`supervisor/tests/test_qa_oversight.py`](../../supervisor/tests/test_qa_oversight.py) | Focused tests for qa oversight. | [Details](tests.md#supervisor-tests-test-qa-oversight-py) |
| [`supervisor/tests/test_routed.py`](../../supervisor/tests/test_routed.py) | Focused tests for routed. | [Details](tests.md#supervisor-tests-test-routed-py) |
| [`supervisor/tests/test_state_schema.py`](../../supervisor/tests/test_state_schema.py) | Focused tests for state schema. | [Details](tests.md#supervisor-tests-test-state-schema-py) |
| [`supervisor/tests/test_supervisor.py`](../../supervisor/tests/test_supervisor.py) | Focused tests for supervisor. | [Details](tests.md#supervisor-tests-test-supervisor-py) |
| [`supervisor/tests/test_unified_evidence.py`](../../supervisor/tests/test_unified_evidence.py) | Focused tests for unified evidence. | [Details](tests.md#supervisor-tests-test-unified-evidence-py) |
| [`supervisor/tests/test_unified_strategy.py`](../../supervisor/tests/test_unified_strategy.py) | Focused tests for unified strategy. | [Details](tests.md#supervisor-tests-test-unified-strategy-py) |
| [`supervisor/tests/test_windows_protected_worker.py`](../../supervisor/tests/test_windows_protected_worker.py) | Focused tests for windows protected worker. | [Details](tests.md#supervisor-tests-test-windows-protected-worker-py) |

## Operator tools

| File | Purpose | Reference |
| --- | --- | --- |
| [`tools/adoption.py`](../../tools/adoption.py) | Records resumable intake, fingerprints source and evidence, coordinates independent plan review and launches delegated execution. | [Details](tools-modules.md#tools-adoption-py) |
| [`tools/benchmark_efficiency.py`](../../tools/benchmark_efficiency.py) | Measures synthetic journal and projection workloads for a bounded efficiency experiment. | [Details](tools-modules.md#tools-benchmark-efficiency-py) |
| [`tools/benchmark_qa.py`](../../tools/benchmark_qa.py) | Compares synchronous and asynchronous QA using a deterministic model double and optional injected faults. | [Details](tools-modules.md#tools-benchmark-qa-py) |
| [`tools/deploy_demo.py`](../../tools/deploy_demo.py) | Deploys a verified local demo release from a recorded project configuration. | [Details](tools-modules.md#tools-deploy-demo-py) |
| [`tools/install_apple_node.py`](../../tools/install_apple_node.py) | Installs an authorized Apple native node using the supplied enrollment bundle. | [Details](tools-modules.md#tools-install-apple-node-py) |
| [`tools/migrate_plan.py`](../../tools/migrate_plan.py) | Migrates a quiescent profile to a separately reviewed plan while retaining evidence and the delivered floor. | [Details](tools-modules.md#tools-migrate-plan-py) |
| [`tools/native_companion.py`](../../tools/native_companion.py) | Bundles or installs a native node and prepares platform smoke fixtures. | [Details](tools-modules.md#tools-native-companion-py) |
| [`tools/native_node.py`](../../tools/native_node.py) | Starts the native node listener with an operator configuration and optional stop marker. | [Details](tools-modules.md#tools-native-node-py) |
| [`tools/native_setup.py`](../../tools/native_setup.py) | Thin command entry point for native_qa.setup. | [Details](tools-modules.md#tools-native-setup-py) |
| [`tools/native_static_smoke.py`](../../tools/native_static_smoke.py) | Smoke-checks the local static web browser runtime against controlled content. | [Details](tools-modules.md#tools-native-static-smoke-py) |
| [`tools/native_web_smoke.py`](../../tools/native_web_smoke.py) | Smoke-checks container web infrastructure against a known fixture. | [Details](tools-modules.md#tools-native-web-smoke-py) |
| [`tools/onboard.py`](../../tools/onboard.py) | Selects the control workspace, initializes kickoff, handles discovery, approval and profile preparation. | [Details](tools-modules.md#tools-onboard-py) |
| [`tools/onboarding_plan.py`](../../tools/onboarding_plan.py) | Extracts and preserves scope, requests ID-bound judgments, validates evidence and assembles executable plans. | [Details](tools-modules.md#tools-onboarding-plan-py) |
| [`tools/prepare.py`](../../tools/prepare.py) | Pins runtime and protected suite inventories and writes an operator-owned profile or migration profile. | [Details](tools-modules.md#tools-prepare-py) |

## Guest readiness checks

| File | Purpose |
| --- | --- |
| [`supervisor/tests/test_guest_readiness.py`](../../supervisor/tests/test_guest_readiness.py) | Checks provider availability scheduling and idle detection of registration and receipt changes. | [Details](execution.md) |
