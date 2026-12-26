# Development

## Layout and boundaries

The Python entry points use the standard library and import sibling modules from the checkout. `tools/` contains setup and onboarding commands. `supervisor/` contains orchestration, trust boundaries, schemas, prompts, dashboard and tests. `examples/` contains disposable fixtures. See the [file reference](reference/files.md) for individual paths and [module reference](reference/modules.md) for source interfaces.

Keep operator-owned contracts, runtime inventories and state outside editable source. Changes to prompts, schema or evidence formats can change gate identities. Preserve historical records and use the reviewed migration paths when needed. Do not infer new product goals from a legacy implementation detail.

## Focused checks

Follow the root AGENTS testing preference. Choose the smallest test relevant to the changed behavior. Examples from the checkout follow.

```powershell
python -B -m unittest discover -s supervisor/tests -p test_onboarding_planner.py -v
python -B -m unittest discover -s supervisor/tests -p test_qa_oversight.py -v
python -B -m unittest discover -s supervisor/tests -p test_dashboard.py -v
```

These are alternatives for different changes. Many tests use fake Codex, local subprocesses or provider doubles. Windows protected-worker and native infrastructure checks require their actual environments. A fixture pass does not establish a live model or guest result. Diagnose a failed focused check and rerun that check after correction.

## CI

`.github/workflows/regression.yml` defines the actual event triggers and selected checks. Read it before relying on hosted coverage. Do not launch broad CI or full local suites for routine documentation work.

## Change discipline

Read [goals](product-goals.md), [roadmap](roadmap.md) and [status](implementation-status.md) before implementation. Trace the relevant entry point and evidence boundary. Update canonical documentation, the file reference and status when behavior or demonstrated results change. Preserve the user's working tree and historical handoffs. Record live verification separately from code inspection.

## Documentation builds

From the repository root install the docs-only dependency with
`python -m pip install -r requirements-docs.txt`. Run
`python -m mkdocs build --strict` for a strict build or
`python -m mkdocs serve` for local search. The public site includes only
`documentation/public/`. Technical references, session handoffs and operator
evidence stay in the repository outside the site.
