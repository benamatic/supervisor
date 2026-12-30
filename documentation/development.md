# Development

## Layout and boundaries

Read [AGENTS.md](../AGENTS.md), [goals](product-goals.md), [roadmap](roadmap.md), [status](implementation-status.md) and the [file reference](reference/files.md). Trace the actual owning component. The v0.4.0 core uses the Python standard library, a unified command under `tools/supervisor.py`, an authenticated loopback service, a small deterministic sprint loop, separate departmental adapters and sealed evidence. See [architecture](architecture.md) and [module reference](reference/modules.md).

The [engineering constitution](../supervisor/templates/engineering_constitution.md) is universal construction guidance. The runtime injects the current version into Engineering prompts and records its exact byte digest. Avoid duplicate policy and new mandatory phases; preserve approved outcomes and evidence. Keep operator-owned contracts, credentials, runtime inventories, protected checks and state outside editable product source. Changes to prompts, schema and evidence bindings can affect receipt applicability. Preserve historical proof and use the applicable reviewed migration paths.

## Release CI

Push and pull-request jobs run on Windows and Ubuntu. The [regression runner](https://github.com/benamatic/supervisor/blob/v0.4.4/.github/regression.py) loads the selected cases from the current checkout. It also exercises the v2 coordinator, grouped QA, onboarding, project settings and a clean install. Cases that invoke retired v0.3 task, demo or QA execution APIs run separately on the pinned v0.3.13 source commit. Both suites must succeed. Retain the historical Git tags for compatibility. Manual Windows discovery includes the broader historical test archive.

Regenerate the content inventory with `python -B tools/install_supervisor.py --write-manifest` from a clean source tree. Build the ZIP from the manifest and its listed files. Exclude tests, temporary trials and local credentials. Verify an installation from the extracted ZIP.

## Complexity check

From a development checkout, run these commands in a disposable Python environment. Only the Radon AST visitor is used.

```powershell
python -m pip install --no-deps --only-binary=:all: --require-hashes -r .github/requirements-complexity.txt
python -B .github/complexity.py --base origin/main
python -B .github/test_complexity.py
```

Use Python 3.12 and regenerate the inventory after changing distributed files. The local `--base` option compares the working tree with the named commit. Omitting it requests only the absolute check. A requested comparison that cannot be made fails after reporting the absolute result.

Radon 6.0.1 scores every function and method in the release manifest, including async and nested definitions. Each definition counts once. Class aggregates, tests, lab scripts and other languages are outside the metric.

- Every definition must score at most 30. A new definition must score at most 10.
- The mean of 8 is advisory. Removing a trivial wrapper can raise the mean while lowering total complexity.
- The check matches by file path and qualified name. Moving to another file or scope, or renaming, counts as new. Moving within the same scope does not. For repeated names, identical syntax matches first, occurrence by occurrence. Remaining edits can use the remaining old slots. If additions outnumber those slots, all unmatched occurrences in that group face the new-code limit.
- The job summary shows changes in function count, adjusted complexity, duplicate groups and Python file count. Growth over 10% prompts review. Adjusted complexity sums each score minus one. Duplicate groups count distinct function bodies with identical Python syntax trees appearing at least twice, ignoring signatures and locations. These signals guide review. They do not measure cognitive complexity or a percentage of duplicated lines.

Actions fetches full history for the complexity job. Pull requests compare the tested checkout with its merge base against the event's base SHA. Pushes use the previous tip, including all commits in a push. A newly created branch with a zero previous SHA uses the merge base with the fetched default branch. For manual runs supply the full comparison commit SHA in `base`. A missing tip, unreachable commit, missing merge base or initial default branch with no predecessor leaves the comparison unavailable and fails the job. Use a manual run with an available reviewed base to compare such a revision.

A low score alone cannot establish correctness. Preserve short-circuit evaluation, early exits, exception handling and the order of evidence and state writes. Check each changed boundary with realistic success and failure cases. See [implementation status](implementation-status.md) for measured results.

## Focused checks

Follow the root AGENTS testing preference. Choose the smallest relevant check. These are alternatives for affected seams from the checkout:

```powershell
python -B -m unittest supervisor.tests.test_qa_batch
python -B -m unittest supervisor.tests.test_intake_assurance
python -B -m unittest supervisor.tests.test_continuation_core
python -B -m unittest supervisor.tests.test_completion_projection
python -B -m unittest supervisor.tests.test_qa_oracle
```

No broad test suite, CI campaign or automatic provider/VM launch is necessary merely to update docs or correct an isolated defect. Fixtures can check contract validation, readiness, orchestration or projection. A fixture pass does not establish a live model, product or guest outcome. Diagnose a failed relevant check and rerun that check after correction.

The [implementation status](implementation-status.md) and [implementation plan](v0.4.0-rearchitecture-implementation-plan.md) distinguish the immediate core candidate from subsequent actual application qualification. Keep existing approved project acceptance requirements during supervised execution. Preserve existing project checkpoints and avoid unnecessary qualification runs or provisioning.

## Release and documentation discipline

Inspect the checked-in CI workflow before relying on hosted coverage. Do not launch broad CI for routine documentation work. Update owning references, the file map and evidence status when behavior changes. Preserve historical handoffs, source and project checkpoints. Use generic examples in public material.

A packaged build must reflect the actual committed files and current release inventory. Use existing installer and release manifest tools. Packaging evidence establishes byte identity, while live acceptance requires separate observations. See [implementation status](implementation-status.md) and [operations](operations.md).

From the repository root install docs-only dependencies if needed with `python -m pip install -r requirements-docs.txt`. Use `python -m mkdocs build --strict` for a strict build or `python -m mkdocs serve` for local search. The public site includes only `documentation/public/`. Technical references, planning handoffs and operator evidence are separate from the public site.
