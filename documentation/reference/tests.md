# Tests and fixtures

The v0.4.0 verification preference is short and directly relevant checks. Inspect code and retained observations first. When developing Supervisor, select only the tests for the changed seam, then rerun affected checks if a correction was needed. Full suites, long benchmarks, live provider setup and repeated application campaigns are separately commissioned work.

The actual test tree is [supervisor/tests](../../supervisor/tests). It includes current v2 checks and earlier fixture tests retained from the v0.3.x implementation. Those earlier tests preserve history and should not be treated as a required current release run indiscriminately.

| Current seam | Representative test or implementation owner |
| --- | --- |
| Canonical project intake and requirement assurance | [test_intake_assurance.py](../../supervisor/tests/test_intake_assurance.py), [project_intake.py](../../supervisor/project_intake.py) |
| Deterministic continuation and bounded technical revision | [test_continuation_core.py](../../supervisor/tests/test_continuation_core.py), [sprint_loop.py](../../supervisor/sprint_loop.py) |
| Independent expected effects and oracle matching | [test_qa_oracle.py](../../supervisor/tests/test_qa_oracle.py), [test_http_projection.py](../../supervisor/tests/test_http_projection.py) |
| Recovery allowance | [test_recovery_allowance.py](../../supervisor/tests/test_recovery_allowance.py), [blocker_recovery.py](../../supervisor/blocker_recovery.py) |
| Completion and current projection | [test_completion_projection.py](../../supervisor/tests/test_completion_projection.py), [completion.py](../../supervisor/completion.py) |
| Native typed contracts and compatible observations | [test_guest_jobs.py](../../supervisor/tests/test_guest_jobs.py), [test_native_observer_compatibility.py](../../supervisor/tests/test_native_observer_compatibility.py) |
| Package inventory | [test_packaging.py](../../supervisor/tests/test_packaging.py), [tools/install_supervisor.py](../../tools/install_supervisor.py) |
| Local operator presentation | [dashboard_data.py](../../supervisor/dashboard_data.py), [service_web.py](../../supervisor/service_web.py), [app.js](../../supervisor/dashboard_static/app.js) |

Run a specifically relevant unittest module or case from the source checkout, for example:

```powershell
python -B -m unittest supervisor.tests.test_continuation_core
```

This example shows invocation syntax, not a blanket requirement or evidence that it was executed on the current source. Focused native intake binding, v2 projection refresh, cycle ID/evidence linking and blocker response shape were checked during core candidate preparation without starting a guest or live dashboard. For the latest core manual candidate, exact source, archive and installed inventory had zero mismatches and the installed help entry point passed. No service or guest was launched for these focused checks. Full owner-directed Windows/Linux application testing is subsequent work.

The neutral source fixtures under [examples](examples.md) may be copied into an authorized disposable workspace. Independent QA must exercise actual criteria when a real project executes; a fixture test or passing mocked provider is not a delivered product observation. Keep existing project-owned checks intact. Do not use a failed historical fixture as a reason to force a migrated project's release status.

Earlier fixture-by-fixture descriptions are preserved in the [v0.3.13 test reference](https://github.com/benamatic/supervisor/blob/v0.3.13/documentation/reference/tests.md).
