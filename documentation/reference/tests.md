# Tests and fixtures

These are source-linked test cases, not recorded passing results. Most use temporary fixtures and doubles. Run a specific case with `python -B -m unittest discover -s supervisor/tests -p test_NAME.py -v`, or run a named method from the test directory. Windows isolation and native provider tests may require host resources.

The test helper `fixture.py` creates disposable profiles; `fake_codex.py` supplies deterministic role responses. The replay helper exercises a controlled unified QA fixture. Tests with live provider or Windows boundaries must be interpreted in their actual environment.

<a id="supervisor-tests-check-unified-replay-fixture-py"></a>
## [supervisor/tests/check_unified_replay_fixture.py](../../supervisor/tests/check_unified_replay_fixture.py)

Exercises replay and boundary behavior against a controlled candidate.

- [exercise](../../supervisor/tests/check_unified_replay_fixture.py#L11)
- [exercise_boundaries_and_unavailable](../../supervisor/tests/check_unified_replay_fixture.py#L52)

<a id="supervisor-tests-fake-codex-py"></a>
## [supervisor/tests/fake_codex.py](../../supervisor/tests/fake_codex.py)

Emulates Codex role results and records calls for deterministic tests.

- [trace_lock](../../supervisor/tests/fake_codex.py#L16)
- [main](../../supervisor/tests/fake_codex.py#L39)

<a id="supervisor-tests-fixture-py"></a>
## [supervisor/tests/fixture.py](../../supervisor/tests/fixture.py)

Builds disposable project/profile fixtures.

- [create_fixture](../../supervisor/tests/fixture.py#L61)

<a id="supervisor-tests-test-adoption-py"></a>
## [supervisor/tests/test_adoption.py](../../supervisor/tests/test_adoption.py)

Temporary source and controlled structured responses exercise intake, provenance and delegation. A missing matrix ID or changed source should reject the plan.

**AdoptionTest**

- [adopt current project with nested supervisor checkout](../../supervisor/tests/test_adoption.py#L81)
- [fixture agent verifies baseline and promotes missing behavior](../../supervisor/tests/test_adoption.py#L120)
- [inventory preserves dirty git and rejects sensitive layout](../../supervisor/tests/test_adoption.py#L167)
- [adoption requires full explicit acceptance matrix through approval](../../supervisor/tests/test_adoption.py#L190)
- [interrupted assertion revision can resume](../../supervisor/tests/test_adoption.py#L242)
- [delegated adoption uses bootstrap runtime for continuous launch](../../supervisor/tests/test_adoption.py#L273)
- [delegated plan provenance and resume](../../supervisor/tests/test_adoption.py#L301)
- [review rejection and guided compatibility](../../supervisor/tests/test_adoption.py#L345)


<a id="supervisor-tests-test-agency-integration-py"></a>
## [supervisor/tests/test_agency_integration.py](../../supervisor/tests/test_agency_integration.py)

Exercises repair reproduction, tracker cancellation and migrated profile integration with controlled project evidence.

**AgencyIntegrationTest**

- [protected reproduction with idle or active agency](../../supervisor/tests/test_agency_integration.py#L26)
- [unchanged canonical repair reuses approved requirements](../../supervisor/tests/test_agency_integration.py#L61)
- [protected failure reuses approved requirement](../../supervisor/tests/test_agency_integration.py#L112)
- [tracker monitor cancels and recovers](../../supervisor/tests/test_agency_integration.py#L141)
- [migration preserves delivered assertions](../../supervisor/tests/test_agency_integration.py#L158)


<a id="supervisor-tests-test-atomic-job-py"></a>
## [supervisor/tests/test_atomic_job.py](../../supervisor/tests/test_atomic_job.py)

Windows process ownership test. Requires Windows job-object support and a child process.

**AtomicJobTests**

- [owner death before resume kills suspended child](../../supervisor/tests/test_atomic_job.py#L15)


<a id="supervisor-tests-test-change-qa-py"></a>
## [supervisor/tests/test_change_qa.py](../../supervisor/tests/test_change_qa.py)

Uses synthetic changed paths and check mappings to test impact expansion, retained proof and diagnostic selection.

**ChangeQATests**

- [audio shared and unknown](../../supervisor/tests/test_change_qa.py#L30)
- [task dependency expansion](../../supervisor/tests/test_change_qa.py#L42)
- [derived scopes and pinned boundaries](../../supervisor/tests/test_change_qa.py#L52)
- [boundary and retained proof](../../supervisor/tests/test_change_qa.py#L89)
- [restricted probe detects missing cancellation](../../supervisor/tests/test_change_qa.py#L112)
- [equivalent behavior workload executes fewer assertions](../../supervisor/tests/test_change_qa.py#L137)
- [periodic context focuses but final keeps floor](../../supervisor/tests/test_change_qa.py#L167)
- [modeled check counts and final fallback](../../supervisor/tests/test_change_qa.py#L183)


<a id="supervisor-tests-test-check-artifacts-py"></a>
## [supervisor/tests/test_check_artifacts.py](../../supervisor/tests/test_check_artifacts.py)

Temporary files verify declared producer outputs, transfer and tampering rejection.

**ArtifactTests**

- [environment has only owned artifact paths](../../supervisor/tests/test_check_artifacts.py#L13)
- [transfer and tamper](../../supervisor/tests/test_check_artifacts.py#L25)


<a id="supervisor-tests-test-dashboard-py"></a>
## [supervisor/tests/test_dashboard.py](../../supervisor/tests/test_dashboard.py)

Builds temporary state and runs the local HTTP handler. Checks redaction, stale views, settings revisions and bounded history.

**DashboardTests**

- [accuracy checkpoint roles roadmap and history](../../supervisor/tests/test_dashboard.py#L83)
- [revision and archived legacy ledger](../../supervisor/tests/test_dashboard.py#L109)
- [dead owner and changed evidence are not reported as live](../../supervisor/tests/test_dashboard.py#L126)
- [uninitialized profile does not invent metrics](../../supervisor/tests/test_dashboard.py#L140)
- [http only exposes sanitized known records](../../supervisor/tests/test_dashboard.py#L150)
- [agent settings save and live role resolution](../../supervisor/tests/test_dashboard.py#L184)
- [resource totals and incremental projection](../../supervisor/tests/test_dashboard.py#L246)
- [bounded history and cached ledger](../../supervisor/tests/test_dashboard.py#L260)


<a id="supervisor-tests-test-demo-deployment-py"></a>
## [supervisor/tests/test_demo_deployment.py](../../supervisor/tests/test_demo_deployment.py)

Temporary releases simulate verification and activation failure and confirm restoration.

**DemoDeploymentTests**

- [failed verification and activation restore previous](../../supervisor/tests/test_demo_deployment.py#L13)


<a id="supervisor-tests-test-efficiency-py"></a>
## [supervisor/tests/test_efficiency.py](../../supervisor/tests/test_efficiency.py)

Focused budget, discovery and observation checks with controlled fixtures.

**EfficiencyTests**

- [discovery uses nonpackage test directory](../../supervisor/tests/test_efficiency.py#L16)
- [scope selection skips overlapping directory](../../supervisor/tests/test_efficiency.py#L20)
- [issue reads are deduplicated by number](../../supervisor/tests/test_efficiency.py#L27)
- [conflicting event id does not change history](../../supervisor/tests/test_efficiency.py#L35)

**ObservationTests**

- [known failures cannot expand or hide tests](../../supervisor/tests/test_efficiency.py#L46)

**BudgetTests**

- [budget reserves retry and investigation](../../supervisor/tests/test_efficiency.py#L62)
- [revalidation budget is checkpoint bound](../../supervisor/tests/test_efficiency.py#L71)
- [retention rejects invalid policy](../../supervisor/tests/test_efficiency.py#L77)


<a id="supervisor-tests-test-efficiency-regressions-py"></a>
## [supervisor/tests/test_efficiency_regressions.py](../../supervisor/tests/test_efficiency_regressions.py)

Exercises resource counters, checkpoint boundaries, worker recovery and cached projections using temporary state.

**RegressionTests**

- [real behavior error and setup import errors](../../supervisor/tests/test_efficiency_regressions.py#L24)
- [reobservation preserves known failures and rejects new ones](../../supervisor/tests/test_efficiency_regressions.py#L48)
- [package and nonpackage discovery](../../supervisor/tests/test_efficiency_regressions.py#L84)
- [configured framework requires operator command](../../supervisor/tests/test_efficiency_regressions.py#L102)
- [revalidation block is bound and dependencies unlock](../../supervisor/tests/test_efficiency_regressions.py#L112)
- [orphan worker remains indexed until release](../../supervisor/tests/test_efficiency_regressions.py#L123)
- [owned cycle index tracks late boundaries without directory scan](../../supervisor/tests/test_efficiency_regressions.py#L140)
- [monitor checks parallel and ignores stale response](../../supervisor/tests/test_efficiency_regressions.py#L158)
- [incremental journal suffix and rebuild](../../supervisor/tests/test_efficiency_regressions.py#L184)
- [candidate copy boundary counts and mutation](../../supervisor/tests/test_efficiency_regressions.py#L196)
- [stage hashes once after copy](../../supervisor/tests/test_efficiency_regressions.py#L214)
- [resource projection and protected failure identity](../../supervisor/tests/test_efficiency_regressions.py#L229)
- [retention keeps artifacts and linked work](../../supervisor/tests/test_efficiency_regressions.py#L252)


<a id="supervisor-tests-test-event-stream-py"></a>
## [supervisor/tests/test_event_stream.py](../../supervisor/tests/test_event_stream.py)

Parses synthetic Codex event streams. Incomplete turns and unknown errors must be rejected.

**EventStreamTests**

- [reconnect notice requires completed turn](../../supervisor/tests/test_event_stream.py#L23)
- [unknown error and failed turn still rejected](../../supervisor/tests/test_event_stream.py#L29)


<a id="supervisor-tests-test-final-corrections-py"></a>
## [supervisor/tests/test_final_corrections.py](../../supervisor/tests/test_final_corrections.py)

Checks baseline observation, worker error classification and protected failure admission.

**FinalCorrections**

- [baseline changed tests and removed identity](../../supervisor/tests/test_final_corrections.py#L20)
- [runner unittest classification](../../supervisor/tests/test_final_corrections.py#L55)
- [protected timeout and assertion](../../supervisor/tests/test_final_corrections.py#L79)
- [infrastructure evidence cannot admit canonical repair](../../supervisor/tests/test_final_corrections.py#L99)


<a id="supervisor-tests-test-github-issues-py"></a>
## [supervisor/tests/test_github_issues.py](../../supervisor/tests/test_github_issues.py)

Uses controlled issue responses to test revision and eligibility behavior.

**IssueRoutingTest**

- [revision and blocking](../../supervisor/tests/test_github_issues.py#L10)


<a id="supervisor-tests-test-governance-py"></a>
## [supervisor/tests/test_governance.py](../../supervisor/tests/test_governance.py)

Temporary SQLite and state directories cover transitions, budgets, migration and interrupted ownership.

**GovernanceTests**

- [contract transitions idempotence and legacy import](../../supervisor/tests/test_governance.py#L23)
- [restart after durable acceptance](../../supervisor/tests/test_governance.py#L56)
- [budget scope and stop are trusted](../../supervisor/tests/test_governance.py#L78)
- [migration resumes without rewriting history](../../supervisor/tests/test_governance.py#L96)
- [migration refuses pending promotion and lease](../../supervisor/tests/test_governance.py#L119)
- [quiescent state swap and rollback preserve bytes](../../supervisor/tests/test_governance.py#L133)


<a id="supervisor-tests-test-guest-jobs-py"></a>
## [supervisor/tests/test_guest_jobs.py](../../supervisor/tests/test_guest_jobs.py)

Provider double tests job validation, receipt binding, replay and inconclusive observations. It does not establish a live guest.

**GuestDouble**


**GuestJobTests**

- [approved job and tampering](../../supervisor/tests/test_guest_jobs.py#L59)
- [diagnostic replay](../../supervisor/tests/test_guest_jobs.py#L69)
- [job boundaries](../../supervisor/tests/test_guest_jobs.py#L89)
- [script success without independent probe is inconclusive](../../supervisor/tests/test_guest_jobs.py#L96)
- [reviewed observer without direct probe](../../supervisor/tests/test_guest_jobs.py#L104)


<a id="supervisor-tests-test-intelligent-project-py"></a>
## [supervisor/tests/test_intelligent_project.py](../../supervisor/tests/test_intelligent_project.py)

Runs project-shaped fixtures with controlled worker and command boundaries to test admission and diagnostic repair.

**ProjectIntelligenceTests**

- [routed admission reuse shared and release](../../supervisor/tests/test_intelligent_project.py#L125)
- [missing mandatory worker blocks admission](../../supervisor/tests/test_intelligent_project.py#L148)
- [failed mandatory worker blocks admission](../../supervisor/tests/test_intelligent_project.py#L164)
- [historical proof after check revision](../../supervisor/tests/test_intelligent_project.py#L171)
- [diagnostic repair replays original assertion](../../supervisor/tests/test_intelligent_project.py#L241)
- [baseline observation requires diagnostic replay](../../supervisor/tests/test_intelligent_project.py#L244)


<a id="supervisor-tests-test-native-coverage-py"></a>
## [supervisor/tests/test_native_coverage.py](../../supervisor/tests/test_native_coverage.py)

Checks current native and mixed proof using controlled receipts.

**NativeCoverageTest**

- [native only and mixed require current evidence](../../supervisor/tests/test_native_coverage.py#L19)


<a id="supervisor-tests-test-native-qa-py"></a>
## [supervisor/tests/test_native_qa.py](../../supervisor/tests/test_native_qa.py)

Uses provider doubles and temporary native state for leases, setup, evidence precedence and onboarding. Live host prerequisites are separate.

**Provider**


**NativeTests**

- [selection batch reuse and release](../../supervisor/tests/test_native_qa.py#L74)
- [batch failure reproduction and diagnostic](../../supervisor/tests/test_native_qa.py#L123)
- [batch resets and guards](../../supervisor/tests/test_native_qa.py#L147)
- [android port at create boundary](../../supervisor/tests/test_native_qa.py#L159)
- [build receipt and recovery](../../supervisor/tests/test_native_qa.py#L175)
- [native finding admission and coverage](../../supervisor/tests/test_native_qa.py#L213)
- [setup resume and optional failure](../../supervisor/tests/test_native_qa.py#L247)
- [reviewer finding requires fresh native reproduction](../../supervisor/tests/test_native_qa.py#L265)
- [planned scope and later delivery](../../supervisor/tests/test_native_qa.py#L282)
- [new failure invalidates old final until fresh success](../../supervisor/tests/test_native_qa.py#L302)
- [batched contradiction and diagnostic replay](../../supervisor/tests/test_native_qa.py#L328)
- [repeatability and duplicate corroboration](../../supervisor/tests/test_native_qa.py#L366)
- [scoped recovery and unavailable corroboration](../../supervisor/tests/test_native_qa.py#L370)
- [different candidate requires its own observation](../../supervisor/tests/test_native_qa.py#L374)
- [guest build receipt contract](../../supervisor/tests/test_native_qa.py#L397)
- [readonly release rejects supplied stale context](../../supervisor/tests/test_native_qa.py#L420)
- [corrupt later observation cannot hide contradiction](../../supervisor/tests/test_native_qa.py#L447)
- [required acquisition failure and recovery](../../supervisor/tests/test_native_qa.py#L465)
- [corrupt historical result does not block other candidates](../../supervisor/tests/test_native_qa.py#L484)
- [prelease interruption and reset](../../supervisor/tests/test_native_qa.py#L505)
- [onboarding generates targeted profile](../../supervisor/tests/test_native_qa.py#L523)
- [setup interruption and enrolled probe](../../supervisor/tests/test_native_qa.py#L607)


<a id="supervisor-tests-test-onboarding-py"></a>
## [supervisor/tests/test_onboarding.py](../../supervisor/tests/test_onboarding.py)

Tests deterministic compilation, restricted assertions and dependency validation against temporary plans.

**OnboardingTest**

- [compiled inventory is bound to plan](../../supervisor/tests/test_onboarding.py#L18)
- [invalid assertion identity rejected](../../supervisor/tests/test_onboarding.py#L57)
- [generated assertions never execute host python](../../supervisor/tests/test_onboarding.py#L69)
- [resume and approved compile](../../supervisor/tests/test_onboarding.py#L103)
- [dependency cycle rejected](../../supervisor/tests/test_onboarding.py#L136)


<a id="supervisor-tests-test-onboarding-planner-py"></a>
## [supervisor/tests/test_onboarding_planner.py](../../supervisor/tests/test_onboarding_planner.py)

Controlled planning rows test full matrix retention, prerequisites, ownership and provider registration.

**PlannerTest**

- [full matrix and source reference contract](../../supervisor/tests/test_onboarding_planner.py#L17)
- [live prerequisite keeps eligible engineering](../../supervisor/tests/test_onboarding_planner.py#L38)
- [matrix ownership and pending gate](../../supervisor/tests/test_onboarding_planner.py#L54)
- [native gate requires registered provider](../../supervisor/tests/test_onboarding_planner.py#L81)


<a id="supervisor-tests-test-packaging-py"></a>
## [supervisor/tests/test_packaging.py](../../supervisor/tests/test_packaging.py)

Temporary profiles and runtimes test preparation, path handling and migration boundaries.

**PackagingTests**

- [demo profile pins runtime without modifying example](../../supervisor/tests/test_packaging.py#L18)
- [relative profile paths and permission roots](../../supervisor/tests/test_packaging.py#L35)
- [project commands file](../../supervisor/tests/test_packaging.py#L50)
- [migrate profile preserves existing state](../../supervisor/tests/test_packaging.py#L73)
- [unavailable check cannot be accepted](../../supervisor/tests/test_packaging.py#L104)
- [trusted adapter interface](../../supervisor/tests/test_packaging.py#L108)


<a id="supervisor-tests-test-policy-evolution-py"></a>
## [supervisor/tests/test_policy_evolution.py](../../supervisor/tests/test_policy_evolution.py)

Deterministic scenarios and fixture activation test bounded proposals, independent review and rollback.

**PolicyTests**

- [protected settings and independent critic](../../supervisor/tests/test_policy_evolution.py#L38)
- [comparison protects heldout and corpus](../../supervisor/tests/test_policy_evolution.py#L51)
- [shadow activation canary and rollback](../../supervisor/tests/test_policy_evolution.py#L63)
- [fresh roles shadow and fixture promotion](../../supervisor/tests/test_policy_evolution.py#L85)


<a id="supervisor-tests-test-promotion-py"></a>
## [supervisor/tests/test_promotion.py](../../supervisor/tests/test_promotion.py)

Temporary source trees test collision and undeclared file rejection before promotion.

**PromotionTests**

- [collision is rejected before any original file changes](../../supervisor/tests/test_promotion.py#L13)
- [hidden stage cache is rejected](../../supervisor/tests/test_promotion.py#L36)


<a id="supervisor-tests-test-protected-blackbox-py"></a>
## [supervisor/tests/test_protected_blackbox.py](../../supervisor/tests/test_protected_blackbox.py)

Tests trusted assertion outcomes and rejects forged or unexercised success.

**BlackboxTests**

- [candidate output cannot create trusted success](../../supervisor/tests/test_protected_blackbox.py#L13)
- [empty skipped or unexercised suite fails](../../supervisor/tests/test_protected_blackbox.py#L32)


<a id="supervisor-tests-test-qa-evidence-py"></a>
## [supervisor/tests/test_qa_evidence.py](../../supervisor/tests/test_qa_evidence.py)

Controlled evidence records test ordinary and batched protected result validation.

**EvidenceTests**

- [batch sparse and ordinary evidence](../../supervisor/tests/test_qa_evidence.py#L13)


<a id="supervisor-tests-test-qa-oversight-py"></a>
## [supervisor/tests/test_qa_oversight.py](../../supervisor/tests/test_qa_oversight.py)

Temporary state and controlled reviewers test scheduling, final coverage, findings and release binding.

**OversightTests**

- [final review filename annotations require all proofs](../../supervisor/tests/test_qa_oversight.py#L16)
- [policy and risk](../../supervisor/tests/test_qa_oversight.py#L38)
- [triggers coalesce and do not interrupt active audit](../../supervisor/tests/test_qa_oversight.py#L47)
- [idle and final](../../supervisor/tests/test_qa_oversight.py#L56)
- [final coverage contract](../../supervisor/tests/test_qa_oversight.py#L67)
- [final index rejects unexecuted worker and accepts asserted nonzero exit](../../supervisor/tests/test_qa_oversight.py#L98)
- [findings are bound and critical requires verification](../../supervisor/tests/test_qa_oversight.py#L145)
- [restart preserves completed artifacts and interrupts incomplete](../../supervisor/tests/test_qa_oversight.py#L161)
- [real routed loop runs engineering during audit and final review](../../supervisor/tests/test_qa_oversight.py#L187)
- [synchronous completion binding rejects changed contract](../../supervisor/tests/test_qa_oversight.py#L253)
- [high risk requires synchronous independent review](../../supervisor/tests/test_qa_oversight.py#L282)
- [failed deterministic check never promotes](../../supervisor/tests/test_qa_oversight.py#L292)
- [verified critical blocks affected promotion](../../supervisor/tests/test_qa_oversight.py#L303)
- [only reproduced scoped findings enter break fix](../../supervisor/tests/test_qa_oversight.py#L326)


<a id="supervisor-tests-test-routed-py"></a>
## [supervisor/tests/test_routed.py](../../supervisor/tests/test_routed.py)

Disposable routed profiles and fake Codex cover queue ordering, parallel proposals, retries, scope, stop and resumption.

**RoutedTests**

- [parallel independent assignments and serial promotion](../../supervisor/tests/test_routed.py#L66)
- [overlapping scopes run serially on latest source](../../supervisor/tests/test_routed.py#L87)
- [parallel dependencies are never prefetched](../../supervisor/tests/test_routed.py#L96)
- [parallel failures consume bounded attempts](../../supervisor/tests/test_routed.py#L106)
- [parallel stop and resume](../../supervisor/tests/test_routed.py#L138)
- [parallel crash discards claims before redispatch](../../supervisor/tests/test_routed.py#L158)
- [large requirement set uses bounded independent qa batches](../../supervisor/tests/test_routed.py#L179)
- [serial integration and break fix](../../supervisor/tests/test_routed.py#L192)
- [engineering and qa use separate presets](../../supervisor/tests/test_routed.py#L204)
- [linked repair and false evidence](../../supervisor/tests/test_routed.py#L226)
- [linked repair reapplies unrelated baseline change](../../supervisor/tests/test_routed.py#L242)
- [linked repair conflict blocks without promotion](../../supervisor/tests/test_routed.py#L255)
- [planned requirement and source revalidation](../../supervisor/tests/test_routed.py#L271)
- [gate change invalidates delivered requirement](../../supervisor/tests/test_routed.py#L288)
- [task requirements cancel revise and reintroduce](../../supervisor/tests/test_routed.py#L300)
- [cancel future task and revise accepted task in normal run](../../supervisor/tests/test_routed.py#L320)
- [queue fairness under continuous priority work](../../supervisor/tests/test_routed.py#L333)
- [revised task retries preserve previous revision budget](../../supervisor/tests/test_routed.py#L344)
- [canonical discovery reproduces on separate baseline](../../supervisor/tests/test_routed.py#L356)
- [canonical discovery rejects candidate only failure](../../supervisor/tests/test_routed.py#L370)
- [protected check selection](../../supervisor/tests/test_routed.py#L379)
- [canonical admission requires exact failed baseline evidence](../../supervisor/tests/test_routed.py#L385)
- [orphan worker record blocks dispatch without active attempt](../../supervisor/tests/test_routed.py#L406)
- [blocked repair releases parent](../../supervisor/tests/test_routed.py#L417)
- [explicit protected unittest driver](../../supervisor/tests/test_routed.py#L424)
- [workspace exact inventory and count](../../supervisor/tests/test_routed.py#L452)
- [scope violation and bounded retry](../../supervisor/tests/test_routed.py#L472)
- [stop and resume](../../supervisor/tests/test_routed.py#L489)
- [routing dependency and stale lineage](../../supervisor/tests/test_routed.py#L517)


<a id="supervisor-tests-test-state-schema-py"></a>
## [supervisor/tests/test_state_schema.py](../../supervisor/tests/test_state_schema.py)

Checks malformed state preservation, JSON schema readability and Codex prefix restrictions.

**StateSchemaTests**

- [invalid state is preserved and refused](../../supervisor/tests/test_state_schema.py#L13)
- [published schemas are json](../../supervisor/tests/test_state_schema.py#L28)
- [codex prefix cannot resume or bypass sandbox](../../supervisor/tests/test_state_schema.py#L33)


<a id="supervisor-tests-test-supervisor-py"></a>
## [supervisor/tests/test_supervisor.py](../../supervisor/tests/test_supervisor.py)

Disposable fixture and fake Codex processes exercise fresh cycles, ownership, rejection, stop and recovery.

**SupervisorTests**

- [fresh cycles carry only durable evidence and bounded packets](../../supervisor/tests/test_supervisor.py#L92)
- [invalid and duplicate results never promote](../../supervisor/tests/test_supervisor.py#L136)
- [deferred or rejected wave never promotes](../../supervisor/tests/test_supervisor.py#L158)
- [reused coordinator thread across cycles is rejected](../../supervisor/tests/test_supervisor.py#L174)
- [three distinct failed fixes escalate and other work continues](../../supervisor/tests/test_supervisor.py#L182)
- [repeated identical hypothesis does not spin](../../supervisor/tests/test_supervisor.py#L197)
- [stop active work and resume with new context](../../supervisor/tests/test_supervisor.py#L205)
- [parallel investigators stop and resume safely](../../supervisor/tests/test_supervisor.py#L221)
- [duplicate parallel worker threads are rejected](../../supervisor/tests/test_supervisor.py#L238)
- [interrupt signal stops owned workers](../../supervisor/tests/test_supervisor.py#L247)
- [lock excludes second supervisor and pause](../../supervisor/tests/test_supervisor.py#L271)
- [crashed supervisor releases lock and preserves trace](../../supervisor/tests/test_supervisor.py#L286)
- [changed source requires explicit reconciliation](../../supervisor/tests/test_supervisor.py#L298)
- [scope and identity changes cannot promote](../../supervisor/tests/test_supervisor.py#L310)
- [concurrent external edit is never overwritten](../../supervisor/tests/test_supervisor.py#L326)
- [validator cannot change the candidate it validates](../../supervisor/tests/test_supervisor.py#L337)
- [known blocker is skipped without spinning](../../supervisor/tests/test_supervisor.py#L346)
- [all blocked work starts no model](../../supervisor/tests/test_supervisor.py#L360)
- [existing attempt budget escalates without repeating](../../supervisor/tests/test_supervisor.py#L366)
- [verification only task requires independent evidence](../../supervisor/tests/test_supervisor.py#L378)


<a id="supervisor-tests-test-unified-evidence-py"></a>
## [supervisor/tests/test_unified_evidence.py](../../supervisor/tests/test_unified_evidence.py)

Controlled observations verify replay and dependency evidence boundaries.

**EvidenceTest**

- [observation replay and dependencies](../../supervisor/tests/test_unified_evidence.py#L15)


<a id="supervisor-tests-test-unified-strategy-py"></a>
## [supervisor/tests/test_unified_strategy.py](../../supervisor/tests/test_unified_strategy.py)

Cancellation fixture checks verification strategy and behavioral assertion fidelity.

**UnifiedStrategyTest**

- [cancellation slice](../../supervisor/tests/test_unified_strategy.py#L23)


<a id="supervisor-tests-test-windows-protected-worker-py"></a>
## [supervisor/tests/test_windows_protected_worker.py](../../supervisor/tests/test_windows_protected_worker.py)

Requires Windows protected execution support. Checks real isolated candidate execution and cleanup of recorded grants.

**WindowsProtectedWorkerTests**

- [real protected runner rejects forged count and accepts correct behavior](../../supervisor/tests/test_windows_protected_worker.py#L21)
- [killed worker reconciles external pinned read roots](../../supervisor/tests/test_windows_protected_worker.py#L55)
