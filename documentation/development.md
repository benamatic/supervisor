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

Read the [goals](product-goals.md) and [roadmap](roadmap.md) before implementation. Trace the relevant entry point and evidence boundary. Update canonical documentation and the file reference when behavior or file locations change. Keep live verification records and project-specific handoffs in private workspace storage.
