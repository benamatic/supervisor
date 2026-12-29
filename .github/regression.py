"""Run the selected regression cases on the release that owns each execution API."""
from pathlib import Path
import subprocess
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
TESTS = ROOT / "supervisor/tests"
COMPAT = ROOT / "_compat"
REVISION = "047b369176514a034c18e69d4cc769cdf9904c1c"  # v0.3.13

# These scenarios execute retired task dispatch, QA oversight, demo preparation
# or old plan migration. The current release intentionally refuses those APIs.
# Keep projections and all new tests on the current code by default.
LEGACY = frozenset("""
test_agency_integration.AgencyIntegrationTest.test_migration_preserves_delivered_assertions
test_behavior_redesign.BehaviorRedesignTests.test_coordinator_validates_and_reviews_bound_redesign
test_change_qa.ChangeQATests.test_periodic_context_focuses_but_final_keeps_floor
test_functional_qa_policy.FunctionalPolicyTests.test_only_approved_milestones_trigger_functional_qa
test_intelligent_project.ProjectIntelligenceTests.test_baseline_observation_requires_diagnostic_replay
test_intelligent_project.ProjectIntelligenceTests.test_diagnostic_repair_replays_original_assertion
test_intelligent_project.ProjectIntelligenceTests.test_failed_mandatory_worker_blocks_admission
test_intelligent_project.ProjectIntelligenceTests.test_historical_proof_after_check_revision
test_intelligent_project.ProjectIntelligenceTests.test_missing_mandatory_worker_blocks_admission
test_intelligent_project.ProjectIntelligenceTests.test_parallel_dispatch_preserves_staged_engineering
test_intelligent_project.ProjectIntelligenceTests.test_resource_wait_retains_and_rebases_engineering
test_intelligent_project.ProjectIntelligenceTests.test_routed_admission_reuse_shared_and_release
test_native_qa.NativeTests.test_native_finding_admission_and_coverage
test_native_qa.NativeTests.test_planned_scope_and_later_delivery
test_native_qa.NativeTests.test_readonly_release_rejects_supplied_stale_context
test_packaging.PackagingTests.test_demo_profile_pins_runtime_without_modifying_example
test_packaging.PackagingTests.test_migrate_profile_preserves_existing_state
test_packaging.PackagingTests.test_project_commands_file
test_qa_oversight.OversightTests.test_idle_and_final
test_research_index.ResearchIndexTests.test_only_bound_coordinator_index_is_added
test_routed.RoutedTests.test_cancel_future_task_and_revise_accepted_task_in_normal_run
test_routed.RoutedTests.test_canonical_discovery_rejects_candidate_only_failure
test_routed.RoutedTests.test_canonical_discovery_reproduces_on_separate_baseline
test_routed.RoutedTests.test_engineering_and_qa_use_separate_presets
test_routed.RoutedTests.test_large_requirement_set_uses_bounded_independent_qa_batches
test_routed.RoutedTests.test_linked_repair_and_false_evidence
test_routed.RoutedTests.test_linked_repair_conflict_blocks_without_promotion
test_routed.RoutedTests.test_linked_repair_reapplies_unrelated_baseline_change
test_routed.RoutedTests.test_orphan_worker_record_blocks_dispatch_without_active_attempt
test_routed.RoutedTests.test_overlapping_scopes_run_serially_on_latest_source
test_routed.RoutedTests.test_parallel_crash_discards_claims_before_redispatch
test_routed.RoutedTests.test_parallel_dependencies_are_never_prefetched
test_routed.RoutedTests.test_parallel_failures_consume_bounded_attempts
test_routed.RoutedTests.test_parallel_independent_assignments_and_serial_promotion
test_routed.RoutedTests.test_parallel_stop_and_resume
test_routed.RoutedTests.test_scope_violation_and_bounded_retry
test_routed.RoutedTests.test_serial_integration_and_break_fix
test_routed.RoutedTests.test_stop_and_resume
test_windows_protected_worker.WindowsProtectedWorkerTests.test_killed_worker_reconciles_external_pinned_read_roots
test_windows_protected_worker.WindowsProtectedWorkerTests.test_real_protected_runner_rejects_forged_count_and_accepts_correct_behavior
""".split())

CURRENT = """
test_agent_refs test_dynamic_decisions test_machine_infrastructure
test_codex_catalog test_windows_checks test_windows_restore test_windows_iac_selection
test_onboarding_queue test_onboarding_review test_supervisor_feed
test_final_infrastructure test_continuation_core test_unified_boundary
test_qa_batch test_qa_testing_lab test_engineering_plan test_release_inventory test_guest_readiness.GuestReadinessTests.test_interactive_readiness_receipt
""".split()


def cases(suite):
    for item in suite:
        if isinstance(item, unittest.TestSuite):
            yield from cases(item)
        else:
            yield item


def main():
    revision = subprocess.check_output(["git", "-C", str(COMPAT), "rev-parse", "HEAD"], text=True).strip()
    if revision != REVISION:
        raise RuntimeError("Wrong compatibility checkout")
    sys.path[:0] = [str(TESTS), str(ROOT), str(ROOT / "supervisor")]
    # Resolve the namespace package before legacy tests add tools/supervisor.py.
    import supervisor
    if not hasattr(supervisor, "__path__"):
        raise RuntimeError("Supervisor package shadowed by CLI")
    loader = unittest.TestLoader()
    selected = loader.loadTestsFromNames([*sys.argv[1:], *CURRENT])
    if loader.errors:
        raise RuntimeError("\n".join(loader.errors))
    current = unittest.TestSuite()
    legacy = []
    for case in cases(selected):
        if case.id() in LEGACY:
            legacy.append(case.id())
        else:
            current.addTest(case)
    print(f"Current checkout: {current.countTestCases()} cases", flush=True)
    passed = unittest.TextTestRunner(verbosity=2).run(current).wasSuccessful()
    print(f"Pinned v0.3.13 compatibility: {len(legacy)} cases", flush=True)
    if not legacy:
        raise RuntimeError("No legacy cases selected")
    status = subprocess.run([sys.executable, "-B", "-m", "unittest", "-v", *legacy],
                            cwd=COMPAT / "supervisor/tests").returncode
    return status or int(not passed)


if __name__ == "__main__":
    sys.exit(main())
