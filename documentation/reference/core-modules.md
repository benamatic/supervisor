# Coordinator and shared modules

## Current v0.4.0 ownership and entry points

The following source-linked interfaces define current runtime authority. See the [architecture](../architecture.md), [contract reference](contracts.md) and [execution reference](execution.md) for invariants. The single coordinator owns lifecycle progression, independent of the number of internal Engineering steps.

| Module | Owning interfaces and responsibilities |
| --- | --- |
| [project_intake.py](../../supervisor/project_intake.py) | `submit`, `status`, `clarify`, `investigate`, `review`, `render`, `runtime_pin`, `approve`. Prepare intake, gather source/intent, validate the immutable reviewed revision, optionally bind selected resource policy and admit the exact approved project. Interrupted approval checks retained provider readiness before first admission. |
| [project_contract.py](../../supervisor/project_contract.py) | `validate_message`, `validate_contract`, `canonical_bytes`, `contract_sha256`, `required_criteria`, `criterion_key`, `assignment_header`, `validate_result_binding`. Authoritative validation and identity rules for project contracts and department boundaries. |
| [intake_assurance.py](../../supervisor/intake_assurance.py) | `scope_digest`, `risk_factors`, `prepare`, `verify`. Retains risk-triggered intake coverage and independent expected-effect assurance. |
| [sprint_state.py](../../supervisor/sprint_state.py) | `initialize`, `validate`, `load`, `commit`, `apply_event`, `execution_order`, `revise_execution`, `record_usage`, `budget_hold`. Single version 2 logical state, generation checks, original ledger and permitted deterministic transitions. Controls budget accounting and bounded technical overlays. |
| [sprint_loop.py](../../supervisor/sprint_loop.py) | `accept_project`, `next_action`, `operation`, `run`, `reconcile`, `resolve_blocker`. Coordinates through one owned claim using `_claim_department`, admits measured results via `_engineering_result` and `_qa_result`, promotes through `_promote_candidate` and evaluates completion via `_final_evaluate`. |
| [sprint_runtime.py](../../supervisor/sprint_runtime.py) | `profile_inputs`, `config`, `verified_ref`, `seal_snapshot`, `snapshot_for`, `verify_deliverable_artifact`, `approved_guest_job_ids`, `bind_qa_request_schema` and `Runtime.invoke`. Validates exact operator inputs, trusted files and receipts, prepares and binds actual candidate, and invokes authorized departments under measured execution. |
| [engineering.py](../../supervisor/engineering.py) | `make_assignment`, `validate_result`, `admit_report`, `execute`. Adapts approved intent and candidate into an Engineering assignment; binds the constitution, admits measured candidate, artifact and strategy claims, and delegates internal engineering discretion. |
| [functional_qa.py](../../supervisor/functional_qa.py) | `prepare_intake`, `validate_intake_oracle`, `oracle_selection`, `approved_oracle_selection`, `make_assignment`, `execute`, `validate_result`. Independent QA chooses the sufficient authorized observation via `_validate_selection` and uses `_approved_catalogue`, `_run_local`, `_run_native`, `_run_protected` and `_seal_approved` for real evidence. |
| [observation_evidence.py](../../supervisor/observation_evidence.py) | `verify_receipt`, `admit`, `compatibility`. Independently reopens trusted observations, validates candidate, measurement, expected effect and configuration fingerprints, and determines applicable evidence. |
| [sprint_steering.py](../../supervisor/sprint_steering.py) | `failure_key`, `advance_strategy`. Bounded deterministic routing of repeated defects, stalled progress, repair, split and rearchitecture. |
| [blocker_recovery.py](../../supervisor/blocker_recovery.py) | `eligible`, `make_assignment`, `dispatch_action`, `validate_readiness`, `execute`, `user_request`, `validate_user_response`, `load_knowledge`, `append_knowledge`, `correction_count`. Temporary recovery diagnoses an exact pending operation, validates authorized corrective actions/readiness, and retains compatible knowledge only after a verified retry. |
| [completion.py](../../supervisor/completion.py) | `evaluate`, `record_payload`, `render_delivery`, `inspect_profile`, `project_status`, `ProfileEvidenceReader`. Tests final current source and required evidence, delivery artifact and entry-point applicability against the original contract. Owns completion status and read-only projection. |
| [migrate_v03.py](../../supervisor/migrate_v03.py) | `verify_release`, `inspect`, `map_contract`, `migrate`, `verify_migration_ownership`, `rollback`, `validate`. Explicit compatible release migration preserves source, maps original scope/evidence into v2 under separate reviewed ownership and records rollback boundaries. |
| [local_service.py](../../supervisor/local_service.py), [service_web.py](../../supervisor/service_web.py) | `dispatch`, `lifecycle`, `mutate_once`, `serve` in the service and `projection`, `get`, `mutate` for browser integration. Both reach the same approved lifecycle. |
| [dashboard_data.py](../../supervisor/dashboard_data.py) | `SnapshotReader.collect_v2`, `history_unchanged`. Read-only current state and bound sprint-cycle evidence, with a state signature consistency check before projection. |
| [engine_settings.py](../../supervisor/engine_settings.py), [engines.py](../../supervisor/engines.py) | `resolve`, `read_settings`, `update_settings`, `build_command`, `parse_result`, `planning_request`. Owned role settings and actual Codex engine invocation. |
| [agency.py](../../supervisor/agency.py), [adapter.py](../../supervisor/adapter.py), [inventory.py](../../supervisor/inventory.py), [staged_candidate.py](../../supervisor/staged_candidate.py), [runner.py](../../supervisor/runner.py), [native_qa](../../supervisor/native_qa/) | Retained trusted primitives for ownership, source inventory, stage and promotion, process execution, leases and protected provider operations. Reused by the new coordinator without introducing a second sprint scheduler. |

The raw `agency.run_agency` entry point delegates directly to `sprint_loop.run`. [Change selection](../../supervisor/change_qa.py) supplies `changed_files` under both its own and the existing agency import. [Project execution](../../supervisor/project_runner.py) supplies `tool_search_paths` for the worker and the [readiness probe](../../supervisor/execution_readiness.py). The runtime exports `observation_evidence.reference` as `file_ref` so both paths bind the same resolved file and digest.

## Historical v0.3.x source inventory

The remaining inventory preserves the original inspection of the previous coordinator and its shared primitives. Names and line references reflect that prior source and are retained for migration and research context. Some corresponding modules are retained, while removed paths and superseded operational interfaces can be inspected in the published v0.3.13 release checkout. Use the table above for current lifecycle authority.

<a id="supervisor-adapter-py"></a>
## [supervisor/adapter.py](../../supervisor/adapter.py)

Inventories Git or fixture files, hashes the source tree and supplies task packets without importing product code.

Source description: Read-only project inventories and bounded task selection for the supervisor.

- [16–17](../../supervisor/adapter.py#L16) `read_json(path: Path)`
  - Calls include `json.loads`, `path.read_text`.
- [20–22](../../supervisor/adapter.py#L20) `digest(path: Path)`
  - Calls include `sha`.
- [25–27](../../supervisor/adapter.py#L25) `json_hash(value)`
  - Calls include `json.dumps`, `hashlib.sha256`.
- [30–40](../../supervisor/adapter.py#L30) `checked_file(root: Path, name: str)`
  - Calls include `root.joinpath`, `path.resolve`, `relative.is_absolute`, `path.is_symlink`, `resolved.is_relative_to`, `root.resolve`, `PurePosixPath`, `ValueError`.
  - Explicit exceptions include `ValueError`.
- [43–48](../../supervisor/adapter.py#L43) `git_names(root: Path)`
  - Calls include `subprocess.check_output`, `raw.decode`.
- [51–57](../../supervisor/adapter.py#L51) `excluded_source_path(name: str, exclusions: list[str])`
  - Calls include `normalized.startswith`, `os.path.normcase`.
- [60–71](../../supervisor/adapter.py#L60) `validate_source_excludes(root: Path, exclusions)`
  - Calls include `subprocess.check_output`, `ValueError`, `checked_file`, `PurePosixPath`.
  - Explicit exceptions include `ValueError`.
- [74–80](../../supervisor/adapter.py#L74) `checkout_excludes(source: Path, checkout: Path)`
  - Calls include `source.resolve`, `checkout.resolve`, `checkout.is_relative_to`, `checkout.relative_to`, `validate_source_excludes`.
- [83–94](../../supervisor/adapter.py#L83) `fixture_names(root: Path, exclusions=())`
  - Calls include `os.walk`, `names.extend`, `path.is_symlink`, `Path`, `ValueError`, `getattr`, `excluded_source_path`.
  - Explicit exceptions include `ValueError`.
- [97–104](../../supervisor/adapter.py#L97) `source_names(config: dict)`
  - Calls include `config.get`, `git_names`, `Path`, `excluded_source_path`, `fixture_names`.
- [107–123](../../supervisor/adapter.py#L107) `snapshot(config: dict)`
  - Hashes the source inventory and returns source, tree and candidate identities with the file map.
  - Calls include `root.is_dir`, `path.is_file`, `files.items`, `source_names`, `json_hash`, `ValueError`, `checked_file`, `Path`, `digest`.
  - Explicit exceptions include `ValueError`.
- [125–126](../../supervisor/adapter.py#L125) `_short(value, length=240)`
- [129–130](../../supervisor/adapter.py#L129) `_unique(values)`
  - Calls include `dict.fromkeys`.
- [133–141](../../supervisor/adapter.py#L133) `make_packet(config: dict, state: dict)`
  - Calls include `config.get`, `read_json`, `ValueError`, `Path`.
  - Explicit exceptions include `ValueError`.

<a id="supervisor-agency-py"></a>
## [supervisor/agency.py](../../supervisor/agency.py)

Foreground coordinator. Loads profiles, owns locks and control signals, invokes role phases, runs checks, journals promotion and drives polling and reconciliation.

Source description: Foreground, checkpoint-driven Codex supervisor. Run `python agency.py --help`.

- [34–39](../../supervisor/agency.py#L34) `adapter_for(cfg)`
  - Load an operator-installed, trusted adapter with the project interface.
  - Calls include `importlib.import_module`, `cfg.get`, `AgencyError`, `callable`, `getattr`.
  - Explicit exceptions include `AgencyError`.
- [42–43](../../supervisor/agency.py#L42) **AgencyError**
- [46–50](../../supervisor/agency.py#L46) **Rejected**
  - [47–50](../../supervisor/agency.py#L47) `__init__(self, reason, *, attempt=None, block=False, kind=None)`
- [53–59](../../supervisor/agency.py#L53) `unique_object(pairs)`
  - Calls include `AgencyError`.
  - Explicit exceptions include `AgencyError`.
- [62–66](../../supervisor/agency.py#L62) `load_json(path)`
  - Calls include `json.loads`, `AgencyError`, `Path`.
  - Explicit exceptions include `AgencyError`.
- [69–88](../../supervisor/agency.py#L69) `write_json(path, value)`
  - Calls include `path.parent.mkdir`, `path.with_name`, `tmp.unlink`, `tmp.open`, `json.dump`, `f.write`, `f.flush`, `os.fsync`, `f.fileno`.
- [91–95](../../supervisor/agency.py#L91) `append_json(path, value)`
  - Calls include `f.write`, `f.flush`, `os.fsync`, `f.fileno`, `json.dumps`, `Path`.
- [98–100](../../supervisor/agency.py#L98) `sha_file(path)`
  - Calls include `inventory.sha`, `Path`.
- [103–105](../../supervisor/agency.py#L103) `now()`
  - Calls include `datetime.datetime.now`.
- [108–141](../../supervisor/agency.py#L108) **Lock** — An OS-held lock. The file is retained so there is no unlink race.
  - [110–111](../../supervisor/agency.py#L110) `__init__(self, path)`
    - Calls include `Path`.
  - [113–130](../../supervisor/agency.py#L113) `__enter__(self)`
    - Calls include `msvcrt.locking`, `fcntl.flock`, `self.path.parent.mkdir`, `self.path.open`, `self.file.seek`, `self.file.write`, `self.file.flush`, `self.file.close`, `AgencyError`.
    - Explicit exceptions include `AgencyError`.
  - [132–141](../../supervisor/agency.py#L132) `__exit__(self, *unused)`
    - Calls include `msvcrt.locking`, `fcntl.flock`, `self.file.close`, `self.file.seek`, `self.file.fileno`.
- [144–275](../../supervisor/agency.py#L144) `config_from(path, *, validate=True)`
  - Resolves profile-relative paths, checks source/state separation and validates project, native and QA policies.
  - Calls include `cfg.get`, `qa_oversight.policy`, `change_qa.mappings`, `revisions.items`, `binding.get`, `gov.digest`, `state.is_relative_to`, `source.is_relative_to`, `adapter.validate_source_excludes`.
  - Explicit exceptions include `AgencyError`.
- [278–281](../../supervisor/agency.py#L278) `empty_state()`
- [284–336](../../supervisor/agency.py#L284) `read_state(root)`
  - Loads and validates persisted state, preserving invalid records for operator inspection.
  - Calls include `s.setdefault`, `s.get`, `p.exists`, `dispatch.get`, `pending.items`, `claims.items`, `revisions.values`, `task.get`, `claim.get`.
  - Explicit exceptions include `AgencyError`.
- [339–343](../../supervisor/agency.py#L339) `identity(s)`
  - Calls include `s.get`, `AgencyError`.
  - Explicit exceptions include `AgencyError`.
- [346–368](../../supervisor/agency.py#L346) `snapshot(cfg)`
  - Calls include `cfg.get`, `os.walk`, `s.get`, `actual.update`, `dirs.remove`, `p.is_symlink`, `p.is_junction`, `identity`, `AgencyError`.
  - Explicit exceptions include `AgencyError`.
- [371–377](../../supervisor/agency.py#L371) `safe_relative(name)`
  - Calls include `p.is_absolute`, `name.split`, `PurePosixPath`, `AgencyError`.
  - Explicit exceptions include `AgencyError`.
- [380–389](../../supervisor/agency.py#L380) `safe_path(root, name)`
  - Calls include `root.joinpath`, `root.resolve`, `q.is_symlink`, `p.resolve`, `q.is_junction`, `AgencyError`, `safe_relative`, `hasattr`.
  - Explicit exceptions include `AgencyError`.
- [392–402](../../supervisor/agency.py#L392) `scoped(name, scope)`
  - Calls include `entry.endswith`, `name.startswith`, `safe_relative`, `AgencyError`.
  - Explicit exceptions include `AgencyError`.
- [405–406](../../supervisor/agency.py#L405) `changed_files(a, b)`
  - Calls include `a.keys`, `b.keys`, `a.get`, `b.get`.
- [409–412](../../supervisor/agency.py#L409) `stage_config(cfg, stage, base)`
  - Calls include `base.get`.
- [415–454](../../supervisor/agency.py#L415) `make_stage(cfg, base, stage, cycle_dir, should_stop)`
  - Copies the inventoried baseline into a cycle-owned workspace and checks the copied identity.
  - Calls include `time.monotonic`, `stage.mkdir`, `gov.atomic`, `target.parent.mkdir`, `shutil.copy2`, `inventory.measure`, `source.exists`, `source.is_file`, `target.stat`.
  - Explicit exceptions include `AgencyError`, `Interrupted`.
- [457–459](../../supervisor/agency.py#L457) `control(root)`
  - Calls include `p.exists`, `load_json`.
- [462–463](../../supervisor/agency.py#L462) `signal_control(root, value)`
  - Calls include `write_json`, `now`.
- [466–468](../../supervisor/agency.py#L466) `check_yield(cfg, state, current, root)`
  - Calls include `cfg.get`, `AgencyError`.
  - Explicit exceptions include `AgencyError`.
- [471–475](../../supervisor/agency.py#L471) `failure_count(state, task)`
  - Calls include `task.get`, `row.get`.
- [478–482](../../supervisor/agency.py#L478) `block_applies(block, task, tree_id)`
  - Calls include `block.get`, `task.get`.
- [485–515](../../supervisor/agency.py#L485) `eligible(packet, state, tree_id, candidate_id, mode)`
  - Filters tasks against accepted signatures, prerequisites and source-specific blocks.
  - Calls include `packet.get`, `b.get`, `seen.add`, `result.append`, `d.get`, `task.get`, `p.endswith`, `failure_count`, `AgencyError`.
  - Explicit exceptions include `AgencyError`.
- [518–710](../../supervisor/agency.py#L518) `packet_for(cfg, state, current, *, persist_requirements=True)`
  - Combines adapter data, routed eligibility and the current requirement ledger into the bounded role packet.
  - Calls include `cfg.get`, `routed.enabled`, `approved_plan.verify_profile`, `adapter.make_packet`, `routed.gate_identity`, `p.get`, `routed.requirements`, `routed.synchronize_task_revisions`, `revalidating.update`.
  - Explicit exceptions include `AgencyError`.
- [713–719](../../supervisor/agency.py#L713) `current_policy(cfg, root)`
  - Calls include `policies.active`, `cfg.get`, `options.get`, `AgencyError`.
  - Explicit exceptions include `AgencyError`.
- [722–733](../../supervisor/agency.py#L722) `bounded_packet(p, maximum)`
  - Calls include `p.get`, `json.dumps`, `AgencyError`.
  - Explicit exceptions include `AgencyError`.
- [736–752](../../supervisor/agency.py#L736) `validate_schema(value, schema)`
  - Calls include `value.items`, `value.strip`, `AgencyError`, `validate_schema`.
  - Explicit exceptions include `AgencyError`.
- [755–781](../../supervisor/agency.py#L755) `parse_events(path)`
  - Calls include `path.open`, `line.strip`, `json.loads`, `event.get`, `threads.append`, `re.match`, `AgencyError`.
  - Explicit exceptions include `AgencyError`.
- [784–795](../../supervisor/agency.py#L784) `thread_registry_signature(path)`
  - Calls include `path.stat`, `path.open`, `stream.read`, `stream.seek`, `hashlib.sha256`.
- [798–836](../../supervisor/agency.py#L798) `register_observed(path, root, cycle_id, phase)`
  - Index even interrupted or malformed turns without retaining their context.
  - Calls include `_thread_indexes.get`, `path.is_file`, `path.open`, `registry.exists`, `json.loads`, `ids.add`, `registry.open`, `event.get`, `old.get`.
  - Explicit exceptions include `AgencyError`.
- [839–980](../../supervisor/agency.py#L839) `invoke(cfg, state, root, cycle_dir, phase, envelope, stage, should_stop, *, track_phase=True, invocation_label=None)`
  - Builds a phase envelope, runs Codex with the selected schema, captures events and validates the returned binding.
  - Calls include `active.get`, `json.dumps`, `template.replace`, `agent_settings.select`, `prompt_path.write_text`, `references.extend`, `project.get`, `body.encode`, `cfg.get`.
  - Explicit exceptions include `AgencyError`, `Interrupted`, `Rejected`, `TimeoutError`.
- [983–986](../../supervisor/agency.py#L983) `child_environment()`
  - Calls include `env.pop`.
- [989–1003](../../supervisor/agency.py#L989) `base_env(cfg, cycle_dir, stage, target, base, task)`
  - Calls include `evidence.mkdir`, `env.pop`, `pointer.exists`, `task.get`, `os.getpid`, `Path`, `child_environment`, `load_json`.
- [1006–1014](../../supervisor/agency.py#L1006) `command(cfg, argv, stage, directory, name, env, should_stop, *, timeout=None)`
  - Calls include `time.monotonic`, `run_owned`, `round`, `sha_file`.
- [1017–1020](../../supervisor/agency.py#L1017) `phase_reserve(cfg, active)`
  - Calls include `cfg.get`, `policy.get`, `active.get`.
- [1023–1031](../../supervisor/agency.py#L1023) `check_budget(cfg, state, ceiling)`
  - Calls include `gov.phase_count`, `state.get`, `active.get`, `time.time`, `cfg.get`, `Path`, `TimeoutError`, `phase_reserve`.
  - Explicit exceptions include `TimeoutError`.
- [1034–1037](../../supervisor/agency.py#L1034) `check_unchanged(stage_cfg, target)`
  - Calls include `snapshot`, `AgencyError`.
  - Explicit exceptions include `AgencyError`.
- [1040–1068](../../supervisor/agency.py#L1040) `release_leases(cfg, state, root, cycle_dir, env)`
  - Release only recorded leases with configured identity-checked helpers.
  - Calls include `active.get`, `state.get`, `time.monotonic`, `write_json`, `command`, `append_json`, `TimeoutError`, `Path`, `now`.
  - Explicit exceptions include `TimeoutError`.
- [1073–1212](../../supervisor/agency.py#L1073) `run_checks(cfg, state, root, cycle_dir, stage_cfg, target, base, task, should_stop, key, *, isolated=False, commands=None, qa_candidate=None, count_rules=None, protected_ids=None, continue_on_failure=False, only_indices=None, protected_test_selections=None, diagnostic_probes=None, replay_probes=None)`
  - Freezes the candidate QA plan, launches configured workers and aggregates their recorded results.
  - Calls include `evidence.mkdir`, `cfg.get`, `results.append`, `plan_path.exists`, `all_commands.update`, `project_runner.protected_commands`, `project_runner.check_configuration`, `protected_test_selections.items`, `change_qa.probe_rules`.
  - Explicit exceptions include `AgencyError`, `Interrupted`.
- [1215–1218](../../supervisor/agency.py#L1215) `run_fixture_checks(cfg, state, root, cycle_dir, stage_cfg, target, base, task, should_stop)`
  - Calls include `run_checks`.
- [1220–1224](../../supervisor/agency.py#L1220) `qa_disposition(status, failed, results)`
  - A reviewer cannot override a failed or unavailable project check.
  - Calls include `r.get`.
- [1228–1239](../../supervisor/agency.py#L1228) `durable_copy(source, dest)`
  - Calls include `dest.parent.mkdir`, `dest.with_name`, `shutil.copystat`, `os.replace`, `tmp.unlink`, `tmp.open`, `shutil.copyfileobj`, `dst.flush`, `os.fsync`.
- [1242–1247](../../supervisor/agency.py#L1242) `promote(cfg, state, root, cycle_dir, base, target, stage, task, proof, should_stop)`
  - Enters the journaled promotion path after validation.
  - Calls include `time.monotonic`, `gov.atomic`, `_promote`, `round`.
- [1250–1331](../../supervisor/agency.py#L1250) `_promote(cfg, state, root, cycle_dir, base, target, stage, task, proof, should_stop)`
  - Checks the source baseline and authorized scope, preserves backups and records the committed source change.
  - Calls include `query.write_bytes`, `entries.append`, `adapter.excluded_source_path`, `original.is_file`, `original.unlink`, `cfg.get`, `original.exists`, `staged.is_file`, `n.encode`.
  - Explicit exceptions include `AgencyError`, `Interrupted`.
- [1334–1358](../../supervisor/agency.py#L1334) `change_manifest(cfg, cycle_dir, base, target, stage, task)`
  - Calls include `adapter.excluded_source_path`, `cfg.get`, `patch.writelines`, `difflib.unified_diff`, `patch.write`, `old.is_file`, `new.is_file`, `old.read_text`, `new.read_text`.
  - Explicit exceptions include `Rejected`, `ValueError`.
- [1361–1365](../../supervisor/agency.py#L1361) `unique_ids(items, key)`
  - Calls include `AgencyError`.
  - Explicit exceptions include `AgencyError`.
- [1368–1396](../../supervisor/agency.py#L1368) `record_research(research, stage, task, references, cycle_dir)`
  - Calls include `p.is_absolute`, `seen.add`, `records.append`, `task.get`, `p.is_file`, `allowed.add`, `p.resolve`, `p.is_dir`, `roots.append`.
  - Explicit exceptions include `AgencyError`.
- [1399–1414](../../supervisor/agency.py#L1399) `check_reference_revisions(cfg, cycle_dir, should_stop, phase)`
  - Verify pinned reference HEADs using read-only Git commands.
  - Calls include `cfg.get`, `status.read_bytes`, `out.read_text`, `run_owned`, `AgencyError`, `child_environment`.
  - Explicit exceptions include `AgencyError`.
- [1417–1420](../../supervisor/agency.py#L1417) `check_verdict(result, ids, label)`
  - Calls include `AgencyError`.
  - Explicit exceptions include `AgencyError`.
- [1423–1441](../../supervisor/agency.py#L1423) `previous_failed_qa(root, state, task_id, base)`
  - Return only a failed QA record for this task on the current source.
  - Calls include `state.get`, `rejection.get`, `path.is_file`, `re.fullmatch`, `record.get`, `previous_base.get`, `candidate.get`, `target.get`, `reversed`.
- [1444–1679](../../supervisor/agency.py#L1444) `run_cycle(cfg, state, root, cycle_dir, base, packet, should_stop)`
  - Calls include `routed.enabled`, `gov.contract`, `gov.transition`, `threading.Event`, `gov.admission`, `routed.run`, `gov.discovery`, `reports.values`, `cfg.get`.
  - Explicit exceptions include `AgencyError`, `Interrupted`, `Rejected`.
- [1682–1685](../../supervisor/agency.py#L1682) `task_signature(task)`
  - Calls include `task.items`, `hashlib.sha256`, `json.dumps`.
- [1688–1730](../../supervisor/agency.py#L1688) `recover_stale(cfg, state, root, current)`
  - Reconciles a previous active attempt with durable acceptance, pending workers and promotion journals.
  - Calls include `state.get`, `active.get`, `gov.attempt_state`, `directory.is_dir`, `directory.glob`, `gov.finish`, `last.get`, `decision.get`, `directory.resolve`.
- [1733–1738](../../supervisor/agency.py#L1733) `runs_signature(runs)`
  - Calls include `runs.stat`.
- [1741–1753](../../supervisor/agency.py#L1741) `create_cycle(path)`
  - Register an owned directory without enumerating historical runs.
  - Calls include `path.parent.resolve`, `_worker_indexes.get`, `path.mkdir`, `path.resolve`, `index.setdefault`, `Path`, `runs_signature`.
- [1756–1810](../../supervisor/agency.py#L1756) `pending_worker_records(root)`
  - Index quiescent cycles; unresolved boundaries are always rechecked.
  - Calls include `_worker_indexes.get`, `cycles.update`, `qa_oversight.owned_cycle`, `runs.exists`, `_worker_indexes.pop`, `state_path.exists`, `isolated_worker.pending`, `records.extend`, `index.get`.
  - Explicit exceptions include `AgencyError`.
- [1813–1816](../../supervisor/agency.py#L1813) `uncertain_effects(active)`
  - Calls include `active.get`, `isolated_worker.pending`.
- [1819–1821](../../supervisor/agency.py#L1819) `record_interrupted_policy(cfg, state, active)`
  - Calls include `active.get`, `cfg.get`.
- [1824–1841](../../supervisor/agency.py#L1824) `print_summary(state, signal_value)`
  - Calls include `state.get`, `active.get`, `d.get`, `b.get`, `a.get`.
- [1844–1878](../../supervisor/agency.py#L1844) `policy_role(cfg, root, directory, role, packet, should_stop)`
  - A fresh read-only CLI in an empty workspace, with a separate review budget.
  - Calls include `work.mkdir`, `prompt.write_text`, `agent_settings.select`, `template.replace`, `codex_access.command`, `result.pop`, `json.dumps`, `should_stop`, `write_json`.
  - Explicit exceptions include `AgencyError`, `Interrupted`.
- [1881–1917](../../supervisor/agency.py#L1881) `maybe_review(cfg, root, should_stop)`
  - Calls include `policies.begin_review`, `cfg.get`, `policies.evidence`, `folder.mkdir`, `policies.active`, `policies.proposal`, `policies.review`, `options.get`, `policies.due`.
  - Explicit exceptions include `ValueError`.
- [1920–1977](../../supervisor/agency.py#L1920) `sprint_metrics(cfg, root, active, cycle_dir)`
  - Calls include `gov.attempt_events`, `stage_metrics.is_file`, `promotion.is_file`, `proposal.is_file`, `cfg.get`, `provenance.get`, `row.get`, `time.time`, `previous.get`.
- [1980–1986](../../supervisor/agency.py#L1980) `run_agency(cfg, root, state, resume, limit, continuous=False, poll=15)`
  - Calls include `qa_oversight.shutdown`, `sys.exc_info`, `_dispatch_agency`, `control`.
- [1989–1994](../../supervisor/agency.py#L1989) `_dispatch_agency(cfg, root, state, resume, limit, continuous=False, poll=15)`
  - Calls include `cfg.get`, `github_issues.AssignmentMonitor`, `_run_agency`.
- [1997–2026](../../supervisor/agency.py#L1997) `idle_signature(cfg, root)`
  - Cheap metadata detector. Dispatch still requires a complete snapshot.
  - Calls include `adapter.source_names`, `paths.extend`, `binding.get`, `roots.extend`, `gov.digest`, `root.glob`, `cfg.get`, `paths.append`, `item.get`.
- [2029–2393](../../supervisor/agency.py#L2029) `_run_agency(cfg, root, state, resume, limit, continuous, poll, monitor=None)`
  - Polls eligibility, dispatches work, handles failures and stops when completion or an operator boundary is reached.
  - Calls include `_worker_indexes.pop`, `_thread_indexes.pop`, `gov.recover`, `qa_oversight.recover`, `concurrent_engineers.recover`, `uuid.uuid4`, `state.update`, `state.get`, `policies.completed`.
  - Explicit exceptions include `AgencyError`.
- [2397–2404](../../supervisor/agency.py#L2397) `ownership(cfg, root)`
  - Calls include `os.path.normcase`, `cfg.get`, `hashlib.sha256`, `canonical.encode`, `os.environ.get`, `Path.home`, `Path`, `Lock`.
- [2407–2450](../../supervisor/agency.py#L2407) `reconcile(cfg, root, state)`
  - Checks retained effects under ownership and records operator acknowledgement.
  - Calls include `_worker_indexes.pop`, `qa_oversight.recover`, `concurrent_engineers.recover`, `active.get`, `state.get`, `isolated_worker.reconcile_record`, `cycle.is_relative_to`, `cfg.get`, `stage.is_dir`.
  - Explicit exceptions include `AgencyError`.
- [2453–2564](../../supervisor/agency.py#L2453) `main(argv=None)`
  - Parses commands and dispatches read-only, control and owned execution operations.
  - Calls include `argparse.ArgumentParser`, `parser.add_argument`, `parser.add_subparsers`, `commands.add_parser`, `sub.add_argument`, `parser.parse_args`, `parser.error`, `signal.signal`, `dashboard.serve`.
  - Explicit exceptions include `AgencyError`.

<a id="supervisor-agent-settings-py"></a>
## [supervisor/agent_settings.py](../../supervisor/agent_settings.py)

Loads and validates operator model presets beside the profile; resolves area overrides for each invocation.

Source description: Operator-owned model presets, read afresh before each Codex invocation.

- [29–31](../../supervisor/agent_settings.py#L29) `path_for(profile)`
  - Calls include `profile.with_name`, `Path`.
- [34–42](../../supervisor/agent_settings.py#L34) `validate_preset(value)`
  - Calls include `re.fullmatch`, `ValueError`.
  - Explicit exceptions include `ValueError`.
- [45–52](../../supervisor/agent_settings.py#L45) `validate(value)`
  - Calls include `AREAS.keys`, `areas.items`, `ValueError`, `validate_preset`.
  - Explicit exceptions include `ValueError`.
- [55–62](../../supervisor/agent_settings.py#L55) `load(profile=None)`
  - Calls include `json.load`, `validate`, `path_for`.
- [65–68](../../supervisor/agent_settings.py#L65) `save(profile, value)`
  - Calls include `governance.atomic`, `validate`, `path_for`.
- [71–73](../../supervisor/agent_settings.py#L71) `select(config, phase=None)`
  - Calls include `config.get`, `PHASE_AREAS.get`, `load`.
- [76–80](../../supervisor/agent_settings.py#L76) `view(settings)`
  - Calls include `governance.digest`, `AREAS.items`.

<a id="supervisor-approved-plan-py"></a>
## [supervisor/approved_plan.py](../../supervisor/approved_plan.py)

Compiles the reviewed plan to deterministic files and verifies exact bytes, task mappings, protected checks and delegated approval.

Source description: Deterministic compilation and verification of operator-approved plans.

- [34–36](../../supervisor/approved_plan.py#L34) `validate_check(check)`
  - Calls include `parse_check`.
- [39–173](../../supervisor/approved_plan.py#L39) `render(plan, fingerprint)`
  - Validates the requirement/task graph and check contracts, then renders compiled files and their inventory.
  - Calls include `checks.items`, `plan.get`, `files.update`, `change_qa.mappings`, `covered.update`, `rules.append`, `t.get`, `verification.validate`, `native.identifier`.
  - Explicit exceptions include `ValueError`.
- [176–191](../../supervisor/approved_plan.py#L176) `verify(plan_path, fingerprint, root)`
  - Recreates compiled bytes from the approved plan and compares the complete plain tree.
  - Calls include `plan_path.read_bytes`, `root.rglob`, `json.loads`, `path.is_file`, `raw.decode`, `path.read_bytes`, `value.encode`, `hashlib.sha256`, `expected.items`.
  - Explicit exceptions include `ValueError`.
- [194–230](../../supervisor/approved_plan.py#L194) `verify_profile(config)`
  - Checks the plan, delegation, tasks, requirements and protected suite against the profile.
  - Check the approved artifacts and the actual runner inputs together.
  - Calls include `config.get`, `binding.get`, `suite_root.rglob`, `json.loads`, `path.read_bytes`, `path.is_file`, `value.encode`, `plan.get`, `raw.decode`.
  - Explicit exceptions include `ValueError`.

<a id="supervisor-baseline-observation-py"></a>
## [supervisor/baseline_observation.py](../../supervisor/baseline_observation.py)

Records supported unittest baseline identities and distinguishes known failures from new regressions.

Source description: Candidate-bound, opt-in adoption observations for verbose unittest commands.

- [11–14](../../supervisor/baseline_observation.py#L11) `test_inputs(files)`
  - Calls include `files.items`, `name.endswith`, `Path`.
- [17–64](../../supervisor/baseline_observation.py#L17) `ensure(a, cfg, state, root, base, stop)`
  - Calls include `routed.gate_identity`, `path.exists`, `a.create_cycle`, `a.make_stage`, `a.run_checks`, `gov.atomic`, `a.load_json`, `a.stage_config`, `state.get`.
  - Explicit exceptions include `ValueError`.
- [67–70](../../supervisor/baseline_observation.py#L67) `archive(root, record)`
  - Calls include `path.exists`, `gov.atomic`, `gov.digest`.
- [73–77](../../supervisor/baseline_observation.py#L73) `verify_evidence(a, record)`
  - Calls include `path.is_file`, `a.sha_file`, `Path`, `ValueError`.
  - Explicit exceptions include `ValueError`.
- [80–92](../../supervisor/baseline_observation.py#L80) `observations(a, commands, results)`
  - Calls include `observation.parse`, `rows.append`, `result.get`, `a.sha_file`, `log.read_text`, `ValueError`, `Path`.
  - Explicit exceptions include `ValueError`.
- [95–115](../../supervisor/baseline_observation.py#L95) `evaluate(a, cfg, root, base, target, results, *, complete)`
  - Calls include `a.load_json`, `record.get`, `a.identity`, `routed.gate_identity`, `observation.permits`, `old_inputs.items`, `verify_evidence`, `ValueError`, `observations`.
  - Explicit exceptions include `ValueError`.
- [118–124](../../supervisor/baseline_observation.py#L118) `advance(root, checkpoint, rows, files)`
  - Calls include `json.loads`, `record.update`, `gov.atomic`, `path.read_text`, `archive`, `test_inputs`.

<a id="supervisor-canonical-refresh-py"></a>
## [supervisor/canonical_refresh.py](../../supervisor/canonical_refresh.py)

Revalidates delivered requirements against the current canonical source when proof has become stale.

Source description: Refresh stale baseline defects using the ordinary failed-check reproduction.

- [7–53](../../supervisor/canonical_refresh.py#L7) `refresh(a, cfg, state, root, base, stop)`
  - Calls include `state.get`, `a.write_json`, `a.adapter_for`, `statuses.items`, `cfg.get`, `tasks.get`, `repairs.get`, `status.update`, `origin.get`.
  - Explicit exceptions include `ValueError`.

<a id="supervisor-change-qa-py"></a>
## [supervisor/change_qa.py](../../supervisor/change_qa.py)

Selects affected protected checks and validates carried proof, dependency boundaries and diagnostic replay bindings.

Source description: Conservative, operator-declared behavioral impact and retained proof.

- [11–23](../../supervisor/change_qa.py#L11) `initial_policy(plan)`
  - Native paths are impact hints. Only reviewed declarations close a boundary.
  - Calls include `plan.get`, `declared.get`, `row.get`.
- [26–36](../../supervisor/change_qa.py#L26) `policy(cfg)`
  - Calls include `cfg.get`, `p.get`, `ValueError`.
  - Explicit exceptions include `ValueError`.
- [39–65](../../supervisor/change_qa.py#L39) `mappings(cfg)`
  - Calls include `p.get`, `rows.items`, `rows.update`, `row.get`, `json.loads`, `rows.keys`, `extra.keys`, `path.startswith`, `hashlib.sha256`.
  - Explicit exceptions include `ValueError`.
- [68–108](../../supervisor/change_qa.py#L68) `derived_mappings(cfg, required, rules)`
  - Task scopes suggest impact only. Completeness requires an explicit boundary.
  - Calls include `result.values`, `cfg.get`, `json.loads`, `data.get`, `rows.items`, `t.get`, `required.keys`, `result.setdefault`, `row.get`.
- [111–112](../../supervisor/change_qa.py#L111) `matches(path, scope)`
  - Calls include `scope.endswith`, `path.startswith`.
- [115–124](../../supervisor/change_qa.py#L115) `dependency_inputs(ids, rows)`
  - Return the reviewed transitive requirement and file scope for a check.
  - Calls include `pending.pop`, `reached.add`, `pending.extend`, `rows.get`.
- [127–204](../../supervisor/change_qa.py#L127) `select(cfg, required, rules, before, after, assigned=(), force=None, *, review=False)`
  - Combines changed paths, dependency relationships and required checks; incomplete boundaries force wider verification.
  - A complete mapping is an operator assertion of a closed dependency boundary.
  - Calls include `rows.items`, `required.keys`, `pending.pop`, `seen.add`, `rows.get`, `pending.extend`, `impacted.update`, `checks.append`, `row.get`.
- [207–222](../../supervisor/change_qa.py#L207) `task_dependents(cfg, task, required)`
  - Scheduling dependencies conservatively expand delivered behavior scope.
  - Calls include `json.loads`, `cfg.get`, `data.get`, `reached.update`, `t.get`, `Path`.
- [225–247](../../supervisor/change_qa.py#L225) `boundary(cfg, rule, required, files, gate, rows=None)`
  - Calls include `gov.digest`, `required.keys`, `pending.pop`, `rows.get`, `row.get`, `files.items`, `rule.get`, `ids.add`, `pending.append`.
- [250–267](../../supervisor/change_qa.py#L250) `previous(a, root, state)`
  - Only accepted, hash-bound reports can supply original worker proof.
  - Calls include `state.get`, `a.load_json`, `report.get`, `decision.get`, `path.is_file`, `a.sha_file`, `reversed`, `Path`.
- [270–312](../../supervisor/change_qa.py#L270) `valid_origin(a, root, proof, rule=None, cfg=None, cache=None)`
  - Calls include `a.load_json`, `codex_access.project_check_evidence`, `rule.get`, `worker.get`, `cfg.get`, `a.sha_file`, `v.replace`, `row.get`, `proof.get`.
- [315–348](../../supervisor/change_qa.py#L315) `prepare(a, cfg, root, state, required, rules, base, target, ids, gate, force=None)`
  - Records selection and proof boundaries for the frozen candidate.
  - Calls include `report.update`, `project_runner.runtime`, `project_runner.verify_inventory`, `cfg.get`, `gov.digest`, `old.get`, `item.update`, `a.identity`, `proof.get`.
- [351–371](../../supervisor/change_qa.py#L351) `finish(a, report, rules, summary, root=None, cfg=None)`
  - Finalizes executed and retained proof against worker results.
  - Calls include `a.load_json`, `by_index.get`, `gov.digest`, `a.sha_file`, `proof.update`, `row.get`, `Path`, `valid_origin`.
- [374–415](../../supervisor/change_qa.py#L374) `probe_rules(cfg, proposals, allowed)`
  - Compile bounded data to the same restricted assertion grammar as approved checks.
  - Calls include `command.get`, `protected_assertions.parse`, `result.append`, `p.get`, `policy`, `ValueError`.
  - Explicit exceptions include `ValueError`.
- [418–427](../../supervisor/change_qa.py#L418) `expand(required, proposals)`
  - Calls include `ValueError`.
  - Explicit exceptions include `ValueError`.
- [430–441](../../supervisor/change_qa.py#L430) `expansion_checks(cfg, required, checks, requested)`
  - Calls include `ids.update`, `required.items`, `rows.get`, `ids.add`, `pending.append`, `entry.get`, `pending.pop`, `check.get`, `derived_mappings`.
- [444–489](../../supervisor/change_qa.py#L444) `replay_binding(a, cfg, root, summary, digest, index, candidate)`
  - Binds a diagnostic repair to its original reviewed assertion and evidence.
  - Reconstruct a defect probe from its original trusted worker plan.
  - Calls include `codex_access.project_check_evidence`, `a.load_json`, `row.get`, `command.get`, `gov.digest`, `a.sha_file`, `path.is_relative_to`, `project_runner.check_configuration`, `plan.get`.
  - Explicit exceptions include `ValueError`.
- [492–497](../../supervisor/change_qa.py#L492) `verify_replay(a, cfg, root, binding)`
  - Calls include `replay_binding`, `ValueError`.
  - Explicit exceptions include `ValueError`.

<a id="supervisor-check-artifacts-py"></a>
## [supervisor/check_artifacts.py](../../supervisor/check_artifacts.py)

Validates declared check outputs and transfers only verified producer artifacts to later check workers.

Source description: Declared build artifacts confined to one attempt and verified at transfer.

- [9–29](../../supervisor/check_artifacts.py#L9) `declarations(config)`
  - Calls include `config.get`, `seen.add`, `path.is_absolute`, `path.as_posix`, `order.index`, `ValueError`, `PurePosixPath`.
  - Explicit exceptions include `ValueError`.
- [32–37](../../supervisor/check_artifacts.py#L32) `inventory(root, names)`
  - Calls include `root.rglob`, `path.is_file`, `path.relative_to`, `verify_plain_tree`, `ValueError`, `sha`, `relative_file`.
  - Explicit exceptions include `ValueError`.
- [40–69](../../supervisor/check_artifacts.py#L40) `prepare_inputs(evidence, scratch, stem, plan, plan_hash, rows)`
  - Copy declared outputs from successful producers in this same cycle.
  - Calls include `inputs.mkdir`, `outputs.mkdir`, `json.loads`, `dest.mkdir`, `record.get`, `path.parent.mkdir`, `shutil.copy2`, `inventory`, `ValueError`.
  - Explicit exceptions include `ValueError`.
- [72–78](../../supervisor/check_artifacts.py#L72) `finish(inputs, outputs, transfers, rows, stem)`
  - Calls include `transfers.items`, `files.items`, `next`, `inventory`, `ValueError`.
  - Explicit exceptions include `ValueError`.

<a id="supervisor-codex-access-py"></a>
## [supervisor/codex_access.py](../../supervisor/codex_access.py)

Constructs sandboxed Codex commands and validates the provenance of review and command evidence.

Source description: Construct fail-closed Codex permission profiles for disposable workspaces.

- [10–20](../../supervisor/codex_access.py#L10) `review_artifact(path, cycle_dir, run_root)`
  - Recognize only supervisor-authored review files in this cycle.
  - Calls include `names.update`, `re.fullmatch`, `Path`.
- [25–35](../../supervisor/codex_access.py#L25) `candidate_call_log(call, expected)`
  - A completed execution has a log; an operational error may precede log creation.
  - Calls include `call.get`, `expected.resolve`, `hashlib.sha256`, `path.read_bytes`, `ValueError`, `Path`.
  - Explicit exceptions include `ValueError`.
- [38–97](../../supervisor/codex_access.py#L38) `project_check_evidence(summary, cycle_dir)`
  - Calls include `json.loads`, `summary.read_text`, `result.get`, `dict.fromkeys`, `re.fullmatch`, `argv.index`, `files.append`, `plan_path.read_bytes`, `re.escape`.
  - Explicit exceptions include `ValueError`.
- [100–120](../../supervisor/codex_access.py#L100) `previous_qa_evidence(path, run_root)`
  - Calls include `json.loads`, `path.read_text`, `record.get`, `files.append`, `re.fullmatch`, `files.extend`, `summary.read_text`, `row.get`, `hashlib.sha256`.
  - Explicit exceptions include `ValueError`.
- [123–207](../../supervisor/codex_access.py#L123) `command(config, stage, *, writable=False, references=None, cycle_dir=None, preset=None)`
  - Calls include `config.get`, `agent_settings.validate_preset`, `agent_settings.select`, `json.dumps`, `bases.append`, `path.resolve`, `check.get`, `path.is_relative_to`, `path.is_absolute`.
  - Explicit exceptions include `ValueError`.

<a id="supervisor-concurrent-engineers-py"></a>
## [supervisor/concurrent_engineers.py](https://github.com/benamatic/supervisor/blob/v0.3.13/supervisor/concurrent_engineers.py)

Prepares up to two independent engineering proposals and transfers completed proposals into serial verification.

Source description: Bounded parallel engineering proposals, with serialized acceptance.

- [15–28](https://github.com/benamatic/supervisor/blob/v0.3.13/supervisor/concurrent_engineers.py#L15) `clear_claim(a, root, state, tid, reason)`
  - Calls include `cycle.glob`, `gov.attempt_state`, `gov.atomic`, `a.write_json`, `a.register_observed`, `gov.finish`, `path.name.removesuffix`, `claim.get`, `a.sprint_metrics`.
  - Explicit exceptions include `ValueError`.
- [31–37](https://github.com/benamatic/supervisor/blob/v0.3.13/supervisor/concurrent_engineers.py#L31) `recover(a, root, state, reason)`
  - Calls include `_jobs.pop`, `state.get`, `clear_claim`, `Path`.
- [40–58](https://github.com/benamatic/supervisor/blob/v0.3.13/supervisor/concurrent_engineers.py#L40) `select(state, tasks)`
  - Chooses compatible ordinary assignments for bounded parallel preparation.
  - Dispatch ordinary assignments; complex repair lineage stays serial.
  - Calls include `t.get`, `first.get`, `a.rstrip`, `b.rstrip`, `a.endswith`, `b.startswith`, `b.endswith`, `a.startswith`, `next`.
- [61–156](https://github.com/benamatic/supervisor/blob/v0.3.13/supervisor/concurrent_engineers.py#L61) `prepare(a, cfg, state, root, base, packet, run_id, tool_version, should_stop, remaining)`
  - Starts bounded independent proposals with ownership records and cancellation controls.
  - Calls include `state.setdefault`, `packet.get`, `routed.gate_identity`, `threading.Event`, `_jobs.get`, `inputs.get`, `a.sha_file`, `a.AgencyError`, `cfg.get`.
  - Explicit exceptions include `a.AgencyError`, `a.Rejected`.
- [159–183](https://github.com/benamatic/supervisor/blob/v0.3.13/supervisor/concurrent_engineers.py#L159) `finish_ready(a, cfg, state, root, job, should_stop)`
  - Calls include `futures.pop`, `a.sprint_metrics`, `a.write_json`, `_jobs.pop`, `future.result`, `time.time`, `gov.finish`, `claim.update`, `wait`.
- [186–241](https://github.com/benamatic/supervisor/blob/v0.3.13/supervisor/concurrent_engineers.py#L186) `consume(a, cfg, state, root, base, task, stage, should_stop)`
  - Reapplies a prepared proposal to the latest baseline for serial verification.
  - Prepare the current verification workspace from a completed proposal.
  - Calls include `gov.atomic`, `claim.get`, `a.load_json`, `a.snapshot`, `gov.finish`, `a.write_json`, `state.get`, `time.time`, `a.Rejected`.
  - Explicit exceptions include `a.Rejected`.

<a id="supervisor-dashboard-py"></a>
## [supervisor/dashboard.py](../../supervisor/dashboard.py)

Serves allowlisted static assets and local JSON endpoints, including revision-checked settings updates.

Source description: Local HTTP dashboard and agent settings for one Supervisor profile.

- [18–27](../../supervisor/dashboard.py#L18) **DashboardServer**
  - [22–27](../../supervisor/dashboard.py#L22) `__init__(self, profile, port=8765)`
    - Calls include `threading.Lock`, `ASSETS.items`, `SnapshotReader`, `Path`.
- [30–147](../../supervisor/dashboard.py#L30) **DashboardHandler**
  - [34–36](../../supervisor/dashboard.py#L34) `log_message(self, *args)`
  - [38–40](../../supervisor/dashboard.py#L38) `setup(self)`
    - Calls include `self.connection.settimeout`.
  - [42–53](../../supervisor/dashboard.py#L42) `send_content(self, status, kind, body, *, head=False)`
    - Calls include `self.send_response`, `self.send_header`, `self.end_headers`, `self.wfile.write`.
  - [55–56](../../supervisor/dashboard.py#L55) `json_response(self, status, value, *, head=False)`
    - Calls include `json.dumps`, `self.send_content`.
  - [58–64](../../supervisor/dashboard.py#L58) `trusted_request(self)`
    - Calls include `origin.lower`, `self.headers.get`.
  - [66–109](../../supervisor/dashboard.py#L66) `respond(self, head=False)`
    - Calls include `re.fullmatch`, `CYCLE.fullmatch`, `agent_settings.load`, `agent_settings.view`, `query.get`, `view.items`, `query.values`, `self.json_response`, `self.trusted_request`.
    - Explicit exceptions include `ValueError`.
  - [111–112](../../supervisor/dashboard.py#L111) `do_GET(self)`
    - Calls include `self.respond`.
  - [114–115](../../supervisor/dashboard.py#L114) `do_HEAD(self)`
    - Calls include `self.respond`.
  - [117–118](../../supervisor/dashboard.py#L117) `reject_mutation(self)`
    - Calls include `self.json_response`.
  - [120–145](../../supervisor/dashboard.py#L120) `do_PUT(self)`
    - Calls include `json.loads`, `agent_settings.validate`, `agent_settings.view`, `agent_settings.save`, `agent_settings.load`, `self.trusted_request`, `self.json_response`, `self.reject_mutation`, `self.headers.get_content_type`.
    - Explicit exceptions include `ValueError`.
- [150–158](../../supervisor/dashboard.py#L150) `serve(profile, port=8765)`
  - Calls include `server.serve_forever`, `ValueError`, `DashboardServer`, `print`, `Path`.
  - Explicit exceptions include `ValueError`.

<a id="supervisor-dashboard-data-py"></a>
## [supervisor/dashboard_data.py](../../supervisor/dashboard_data.py)

Projects state, ledger, lifecycle events and retained evidence into bounded cached dashboard views.

Source description: Read-only, bounded projections of Supervisor records for the operations UI.

- [37–38](../../supervisor/dashboard_data.py#L37) `identifier(value)`
  - Calls include `IDENTIFIER.fullmatch`, `text`.
- [41–52](../../supervisor/dashboard_data.py#L41) `text(value, limit=600)`
  - Only use this on operator-facing task/spec text, never on agent logs.
  - Calls include `re.sub`, `value.replace`, `value.split`.
- [55–56](../../supervisor/dashboard_data.py#L55) `obj(value)`
- [59–60](../../supervisor/dashboard_data.py#L59) `rows(value)`
- [63–64](../../supervisor/dashboard_data.py#L63) `ids(value)`
  - Calls include `dict.fromkeys`, `identifier`.
- [67–68](../../supervisor/dashboard_data.py#L67) `number(value)`
- [71–76](../../supervisor/dashboard_data.py#L71) `stamp(value)`
  - Calls include `datetime.fromisoformat`, `value.replace`, `result.timestamp`.
- [79–80](../../supervisor/dashboard_data.py#L79) `elapsed(start, end)`
  - Calls include `round`.
- [83–84](../../supervisor/dashboard_data.py#L83) `percentage(numerator, denominator)`
  - Calls include `round`.
- [87–88](../../supervisor/dashboard_data.py#L87) `iso(value)`
  - Calls include `datetime.fromtimestamp`.
- [91–102](../../supervisor/dashboard_data.py#L91) `union_time(intervals)`
  - Calls include `round`.
- [105–106](../../supervisor/dashboard_data.py#L105) `phase_role(phase)`
  - Calls include `ROLE_NAMES.get`, `phase.split`.
- [109–119](../../supervisor/dashboard_data.py#L109) `blocker_category(record)`
  - Calls include `re.search`, `obj`.
- [122–147](../../supervisor/dashboard_data.py#L122) `pid_alive(pid)`
  - Calls include `ctypes.WinDLL`, `kernel.OpenProcess`, `os.kill`, `ctypes.POINTER`, `wintypes.DWORD`, `kernel.CloseHandle`, `kernel.GetExitCodeProcess`, `ctypes.get_last_error`, `ctypes.byref`.
- [150–155](../../supervisor/dashboard_data.py#L150) `signature(path)`
  - Calls include `path.stat`.
- [158–180](../../supervisor/dashboard_data.py#L158) `resource_values(metrics)`
  - Extract numeric resource measurements without exposing paths or logs.
  - Calls include `metrics.get`, `values.get`, `number`, `phase_role`, `obj`.
- [183–803](../../supervisor/dashboard_data.py#L183) **SnapshotReader** — A stable in-memory view; never writes or repairs supervisor records.
  - [186–200](../../supervisor/dashboard_data.py#L186) `__init__(self, profile)`
    - Calls include `threading.Lock`, `defaultdict`, `Path`.
  - [202–226](../../supervisor/dashboard_data.py#L202) `read(self, path, *, limit=FILE_LIMIT, loader=None)`
    - Calls include `json.loads`, `path.is_file`, `path.open`, `raw.decode`, `stream.read`, `hashlib.sha256`, `Path`, `signature`, `self.cache.get`.
    - Explicit exceptions include `ValueError`.
  - [228–233](../../supervisor/dashboard_data.py#L228) `state_file(self, root, *parts, **kwargs)`
    - Calls include `root.joinpath`, `path.resolve`, `path.is_relative_to`, `self.read`, `ValueError`.
    - Explicit exceptions include `ValueError`.
  - [235–237](../../supervisor/dashboard_data.py#L235) `configured_path(self, config, key)`
    - Calls include `config.get`.
  - [239–244](../../supervisor/dashboard_data.py#L239) `evidence_record(self, root, aid, name, expected=None)`
    - Calls include `self.state_file`, `obj`.
  - [246–250](../../supervisor/dashboard_data.py#L246) `history_unchanged(self)`
    - Calls include `governance.cursor`.
  - [252–274](../../supervisor/dashboard_data.py#L252) `snapshot(self)`
  - Returns a consistent cached projection or marks the last available projection stale.
    - Calls include `time.monotonic`, `time.time`, `self.history_unchanged`, `self.collect`, `iso`, `ValueError`, `signature`, `self.checked.items`, `self.cache.items`.
    - Explicit exceptions include `ValueError`.
  - [276–762](../../supervisor/dashboard_data.py#L276) `collect(self)`
    - Calls include `governance.events_since`, `time.time`, `block_records.update`, `definitions.items`, `task_map.values`, `reqs.values`, `view_roles.append`, `config.get`, `event.get`.
    - Explicit exceptions include `ValueError`.
  - [764–797](../../supervisor/dashboard_data.py#L764) `evidence_for(self, aid)`
    - Calls include `view.get`, `decision.get`, `path.read_bytes`, `c.get`, `check.get`, `checks.append`, `state.get`, `path.resolve`, `path.is_file`.
  - [799–803](../../supervisor/dashboard_data.py#L799) `history_page(self, offset, limit)`
    - Calls include `self.snapshot`.

<a id="supervisor-demo-deployment-py"></a>
## [supervisor/demo_deployment.py](../../supervisor/demo_deployment.py)

Verifies and activates immutable local demo releases with rollback on failed activation.

Source description: A local, explicitly operator-invoked deployment adapter for disposable demos.

- [11–20](../../supervisor/demo_deployment.py#L11) `load_pointer(root)`
  - Calls include `json.loads`, `path.exists`, `path.read_text`, `journal.get`, `pointer.get`, `validate_release`, `ValueError`.
  - Explicit exceptions include `ValueError`.
- [23–35](../../supervisor/demo_deployment.py#L23) `validate_release(root, pointer)`
  - Calls include `json.loads`, `root.resolve`, `gov.digest`, `release.resolve`, `check_files`, `ValueError`.
  - Explicit exceptions include `ValueError`.
- [38–86](../../supervisor/demo_deployment.py#L38) `deploy(root, source, identity, files, verify, *, post_activate=None)`
  - Prepare, verify and atomically activate one immutable local release.
  - Calls include `root.exists`, `release.mkdir`, `gov.atomic`, `root.is_relative_to`, `source.is_relative_to`, `root.mkdir`, `uuid.uuid4`, `gov.digest`, `marker.is_file`.
  - Explicit exceptions include `ValueError`.

<a id="supervisor-evaluation-py"></a>
## [supervisor/evaluation.py](https://github.com/benamatic/supervisor/blob/v0.3.13/supervisor/evaluation.py)

Exercises deterministic policy gates against deliberately faulty scenarios and compares candidate policy results.

Source description: Protected deterministic control-plane benchmark. No model responses are replayed.

- [15–19](https://github.com/benamatic/supervisor/blob/v0.3.13/supervisor/evaluation.py#L15) `corpus()`
  - Calls include `CORPUS.read_bytes`, `json.loads`, `hashlib.sha256`, `ValueError`.
  - Explicit exceptions include `ValueError`.
- [22–59](https://github.com/benamatic/supervisor/blob/v0.3.13/supervisor/evaluation.py#L22) `trial(policy, scenario, seed)`
  - Exercise trusted gates with deterministic, deliberately faulty worker inputs.
  - Calls include `time.perf_counter`, `gov.canonical`, `gov.admission`, `context_history`, `round`, `ValueError`.
  - Explicit exceptions include `ValueError`.
- [62–65](https://github.com/benamatic/supervisor/blob/v0.3.13/supervisor/evaluation.py#L62) `measure(policy)`
  - Calls include `corpus`, `trial`.
- [68–92](https://github.com/benamatic/supervisor/blob/v0.3.13/supervisor/evaluation.py#L68) `compare(incumbent, candidate)`
  - Calls include `measure`, `ValueError`, `metrics`.
  - Explicit exceptions include `ValueError`.

<a id="supervisor-github-issues-py"></a>
## [supervisor/github_issues.py](../../supervisor/github_issues.py)

Reads mapped GitHub issues, binds reviewed revisions and monitors active assignments for changed or unavailable issues.

Source description: Read-only GitHub issue routing for operator-approved local task contracts.

- [15–17](../../supervisor/github_issues.py#L15) **NoRedirect**
  - [16–17](../../supervisor/github_issues.py#L16) `redirect_request(self, *args, **kwargs)`
    - Calls include `ValueError`.
    - Explicit exceptions include `ValueError`.
- [19–28](../../supervisor/github_issues.py#L19) `normalize(issue)`
  - Calls include `issue.get`, `hashlib.sha256`, `json.dumps`, `ValueError`.
  - Explicit exceptions include `ValueError`.
- [30–62](../../supervisor/github_issues.py#L30) `fetch(config, task_id)`
  - Calls include `os.environ.get`, `urllib.request.Request`, `urllib.request.build_opener`, `time.sleep`, `re.fullmatch`, `opener.open`, `repo.split`, `json.load`, `ValueError`.
  - Explicit exceptions include `ValueError`.
- [64–71](../../supervisor/github_issues.py#L64) `mapping_for(config, task_id, state=None)`
  - Calls include `seen.add`, `state.get`, `repair.get`.
- [78–94](../../supervisor/github_issues.py#L78) `observe(config, mapped)`
  - Calls include `time.monotonic`, `_observations.get`, `fetch`.
- [97–111](../../supervisor/github_issues.py#L97) `dispatch_ids(config, state, task_ids)`
  - Fetch each relevant issue once; an unavailable issue blocks only its tasks.
  - Calls include `mappings.values`, `numbers.setdefault`, `mappings.items`, `pool.map`, `numbers.values`, `mapping_for`, `ThreadPoolExecutor`, `observe`.
- [114–130](../../supervisor/github_issues.py#L114) `eligible(config, task_id, state=None)`
  - Calls include `mappings.get`, `seen.add`, `state.get`, `repair.get`, `fetch`.
- [133–136](../../supervisor/github_issues.py#L133) `transient(exc)`
- [139–211](../../supervisor/github_issues.py#L139) **AssignmentMonitor** — Cancel owned work when a mapped issue changes or cannot be verified.
  - [141–148](../../supervisor/github_issues.py#L141) `__init__(self, config, state, interval=5)`
    - Calls include `threading.Event`, `threading.Lock`, `threading.Thread`.
  - [150–152](../../supervisor/github_issues.py#L150) `__enter__(self)`
    - Calls include `self.thread.start`.
  - [154–156](../../supervisor/github_issues.py#L154) `__exit__(self, *unused)`
    - Calls include `self.closed.set`, `self.thread.join`.
  - [158–160](../../supervisor/github_issues.py#L158) `reset(self)`
    - Calls include `self.cancelled.clear`.
  - [162–169](../../supervisor/github_issues.py#L162) `generations(self)`
    - Calls include `active.get`, `result.add`, `claim.get`, `self.state.get`.
  - [171–173](../../supervisor/github_issues.py#L171) `cancelled_for(self, tid, cycle)`
  - [175–211](../../supervisor/github_issues.py#L175) `run(self)`
    - Calls include `threading.Lock`, `pool.shutdown`, `time.monotonic`, `active.get`, `pending.items`, `future.done`, `future.result`, `pool.submit`, `due.items`.
- [214–219](../../supervisor/github_issues.py#L214) `make_packet(config, state)`
  - Calls include `state.get`, `local_packet`, `eligible`.

<a id="supervisor-governance-py"></a>
## [supervisor/governance.py](../../supervisor/governance.py)

Owns atomic state writes, SQLite lifecycle events, contract identities, transition checks and budget accounting.

Source description: Single-writer control records. Call mutating functions under agency ownership.

- [30–31](../../supervisor/governance.py#L30) **BudgetExceeded**
- [34–36](../../supervisor/governance.py#L34) `canonical(value)`
  - Calls include `json.dumps`.
- [39–40](../../supervisor/governance.py#L39) `digest(value)`
  - Calls include `hashlib.sha256`, `canonical`.
- [43–44](../../supervisor/governance.py#L43) `utc()`
  - Calls include `datetime.now`.
- [47–58](../../supervisor/governance.py#L47) `atomic(path, value)`
  - Calls include `path.parent.mkdir`, `path.with_name`, `os.replace`, `temp.unlink`, `temp.open`, `f.write`, `f.flush`, `os.fsync`, `f.fileno`.
- [61–83](../../supervisor/governance.py#L61) `_initialize(db, root)`
  - Import the old history once, in the same transaction as schema creation.
  - Calls include `db.execute`, `db.commit`, `legacy.exists`, `legacy.open`, `json.loads`, `line.endswith`, `_insert`.
- [87–117](../../supervisor/governance.py#L87) `_database(root, *, write=False)`
  - Calls include `sqlite3.connect`, `root.mkdir`, `db.commit`, `db.close`, `path.exists`, `db.execute`, `db.rollback`, `path.as_uri`, `Path`.
  - Explicit exceptions include `ValueError`.
- [120–123](../../supervisor/governance.py#L120) `_insert(db, row)`
  - Calls include `db.execute`, `row.get`, `canonical`.
- [126–127](../../supervisor/governance.py#L126) `_rows(db, sql, parameters=())`
  - Calls include `json.loads`, `db.execute`.
- [130–132](../../supervisor/governance.py#L130) `read_events(root)`
  - Calls include `_database`, `_rows`.
- [135–137](../../supervisor/governance.py#L135) `attempt_events(root, attempt_id)`
  - Calls include `_database`, `_rows`.
- [140–145](../../supervisor/governance.py#L140) `phase_count(root, attempt_id, proposal_attempt=None)`
  - Calls include `db.execute`, `_database`.
- [148–151](../../supervisor/governance.py#L148) `recent_events(root, event_type, limit=3)`
  - Calls include `_database`, `_rows`.
- [154–157](../../supervisor/governance.py#L154) `_attempt_state(db, attempt_id)`
  - Calls include `db.execute`.
- [160–162](../../supervisor/governance.py#L160) `attempt_state(root, attempt_id)`
  - Calls include `_database`, `_attempt_state`.
- [165–167](../../supervisor/governance.py#L165) `event_exists(root, event_id)`
  - Calls include `db.execute`, `_database`.
- [170–189](../../supervisor/governance.py#L170) `append(root, event, *, allow_existing=True)`
  - Inserts an event and checks its transition inside one SQLite transaction.
  - Commit an event and its transition check under a single write transaction.
  - Calls include `json.loads`, `db.execute`, `row.get`, `event.items`, `_database`, `_insert`, `ValueError`, `utc`, `_attempt_state`.
  - Explicit exceptions include `ValueError`.
- [192–236](../../supervisor/governance.py#L192) `contract(task, baseline, run_id, attempt_id, policy=POLICY, limits=None, resources=None)`
  - Builds a bounded task contract and hashes its identity after validating scope and resources.
  - Calls include `LIMITS.items`, `task.get`, `requested.get`, `name.rstrip`, `path.is_absolute`, `path.as_posix`, `digest`, `ValueError`, `PurePosixPath`.
  - Explicit exceptions include `ValueError`.
- [239–247](../../supervisor/governance.py#L239) `transition(root, contract, before, after, reason, **details)`
  - Calls include `append`, `ValueError`, `digest`.
  - Explicit exceptions include `ValueError`.
- [250–262](../../supervisor/governance.py#L250) `phase_start(root, contract, phase, calls, started, *, preset=None)`
  - Records phase start and enforces model-call and time budgets.
  - Calls include `time.time`, `digest`, `append`, `BudgetExceeded`.
  - Explicit exceptions include `BudgetExceeded`.
- [265–273](../../supervisor/governance.py#L265) `discovery(root, contract, finding)`
  - Store a proposal for triage. This record never authorizes work.
  - Calls include `finding.get`, `digest`, `append`, `ValueError`.
  - Explicit exceptions include `ValueError`.
- [276–279](../../supervisor/governance.py#L276) `recover(root)`
  - Open the store before reconciling abandoned external work.
  - Calls include `_database`.
- [282–285](../../supervisor/governance.py#L282) `admission(*, expected, observed, scoped, reviewed, validated, stopped=False)`
  - Final trusted gate shared with the protected fixture evaluator.
  - Calls include `ValueError`.
  - Explicit exceptions include `ValueError`.
- [288–297](../../supervisor/governance.py#L288) `finish(root, active, outcome, reason)`
  - Records the terminal outcome for the active contract.
  - Calls include `active.get`, `attempt_state`, `transition`, `ValueError`.
  - Explicit exceptions include `ValueError`.
- [300–301](../../supervisor/governance.py#L300) `_cursor(db)`
  - Calls include `db.execute`.
- [304–306](../../supervisor/governance.py#L304) `cursor(root)`
  - Calls include `_database`, `_cursor`.
- [309–315](../../supervisor/governance.py#L309) `events_since(root, offset, last_id=None)`
  - Read an indexed suffix; reset if the previous cursor no longer exists.
  - Calls include `db.execute`, `_database`, `_cursor`, `_rows`.

<a id="supervisor-inventory-py"></a>
## [supervisor/inventory.py](../../supervisor/inventory.py)

Hashes files and verifies plain trees and pinned inventories; measures copy and hashing resource counters.

Source description: Read-only checks for pinned toolchain inventories and safe paths.

- [16–22](../../supervisor/inventory.py#L16) `measure()`
  - Calls include `_measurement.set`, `_measurement.reset`.
- [25–28](../../supervisor/inventory.py#L25) `count(name, value=1)`
  - Calls include `_measurement.get`, `counters.get`.
- [31–38](../../supervisor/inventory.py#L31) `sha(path: Path)`
  - Calls include `hashlib.sha256`, `h.hexdigest`, `path.open`, `h.update`, `stream.read`, `count`, `iter`.
- [41–42](../../supervisor/inventory.py#L41) `read(path: Path)`
  - Calls include `json.loads`, `path.read_text`.
- [45–46](../../supervisor/inventory.py#L45) `write(path: Path, data)`
  - Calls include `path.write_text`, `json.dumps`.
- [49–70](../../supervisor/inventory.py#L49) `verify_plain_tree(root)`
  - Reject links before a trusted process copies files or changes inherited ACLs.
  - Calls include `todo.pop`, `path.lstat`, `stat.S_ISDIR`, `stat.S_ISLNK`, `os.scandir`, `todo.extend`, `stat.S_ISREG`, `hardlinks.get`, `hardlinks.values`.
  - Explicit exceptions include `ValueError`.
- [73–87](../../supervisor/inventory.py#L73) `verify_inventory(root, manifest, expected_sha256)`
  - Calls include `root.rglob`, `path.is_file`, `root.is_dir`, `path.is_symlink`, `path.is_junction`, `path.relative_to`, `verify_plain_tree`, `read`, `ValueError`.
  - Explicit exceptions include `ValueError`.
- [90–97](../../supervisor/inventory.py#L90) `relative_file(root: Path, name: str)`
  - Calls include `root.joinpath`, `p.is_absolute`, `target.is_symlink`, `root.resolve`, `target.resolve`, `PurePosixPath`, `ValueError`.
  - Explicit exceptions include `ValueError`.

<a id="supervisor-isolated-worker-py"></a>
## [supervisor/isolated_worker.py](../../supervisor/isolated_worker.py)

Creates Windows AppContainer boundaries and owned job processes; records and reconciles temporary grants.

Source description: Windows AppContainer execution for candidate commands.

- [26–61](../../supervisor/isolated_worker.py#L26) `clean_environment(env, scratch, readonly=())`
  - Calls include `allowed.update`, `out.update`, `os.pathsep.join`, `env.items`, `scratch.resolve`, `k.upper`, `path.is_relative_to`, `path.is_dir`, `ValueError`.
  - Explicit exceptions include `ValueError`.
- [64–67](../../supervisor/isolated_worker.py#L64) `_acl(path, *args)`
  - Calls include `subprocess.run`, `Path`.
- [70–73](../../supervisor/isolated_worker.py#L70) `pending(directory)`
  - Calls include `folder.glob`, `json.loads`, `p.read_text`, `Path`.
- [76–78](../../supervisor/isolated_worker.py#L76) `verify_output_tree(root)`
  - Reject worker-created links before the trusted parent reads any output.
  - Calls include `verify_plain_tree`.
- [81–89](../../supervisor/isolated_worker.py#L81) `_session_id()`
  - Calls include `ctypes.WinDLL`, `w.DWORD`, `ctypes.POINTER`, `kernel.ProcessIdToSessionId`, `ctypes.WinError`, `os.getpid`, `ctypes.byref`, `ctypes.get_last_error`.
  - Explicit exceptions include `ctypes.WinError`.
- [92–102](../../supervisor/isolated_worker.py#L92) `_device_definitions(drive)`
  - Calls include `ctypes.WinDLL`, `ctypes.create_unicode_buffer`, `kernel.QueryDosDeviceW`, `ctypes.WinError`, `ctypes.get_last_error`.
  - Explicit exceptions include `ctypes.WinError`.
- [105–112](../../supervisor/isolated_worker.py#L105) `_define_device(drive, target, remove=False)`
  - Calls include `ctypes.WinDLL`, `kernel.DefineDosDeviceW`, `ctypes.WinError`, `ctypes.get_last_error`.
  - Explicit exceptions include `ctypes.WinError`.
- [115–116](../../supervisor/isolated_worker.py#L115) `_mapping_target(root)`
  - Calls include `Path`.
- [119–130](../../supervisor/isolated_worker.py#L119) `_release_mapping(mapping, *, strict)`
  - Calls include `_device_definitions`, `_define_device`, `_session_id`, `ValueError`, `RuntimeError`.
  - Explicit exceptions include `RuntimeError`, `ValueError`.
- [133–137](../../supervisor/isolated_worker.py#L133) `_plan_mapping(root)`
  - Calls include `next`, `RuntimeError`, `_mapping_target`, `_session_id`, `_device_definitions`.
  - Explicit exceptions include `RuntimeError`.
- [141–242](../../supervisor/isolated_worker.py#L141) `container(readonly, scratch, directory_metadata=(), fixture_root=None)`
  - Prepares Windows AppContainer permissions and records the grants needed for cleanup.
  - Calls include `ctypes.WinDLL`, `gov.atomic`, `w.LPVOID`, `user.CreateAppContainerProfile`, `w.LPWSTR`, `ctypes.POINTER`, `ctypes.byref`, `record.update`, `subprocess.check_output`.
  - Explicit exceptions include `RuntimeError`, `ValueError`, `ctypes.WinError`.
- [245–347](../../supervisor/isolated_worker.py#L245) `reconcile_record(path, state_root, toolchain_root=None, config=None)`
  - Removes only recorded grants after checking the recorded ownership and operator acknowledgement.
  - Remove only a recorded package's grants after explicit operator acknowledgement.
  - Calls include `json.loads`, `record.get`, `ctypes.WinDLL`, `user.DeriveAppContainerSidFromAppContainerName`, `record.update`, `gov.atomic`, `path.read_text`, `re.fullmatch`, `approved.add`.
  - Explicit exceptions include `RuntimeError`, `ValueError`, `ctypes.WinError`.
- [350–482](../../supervisor/isolated_worker.py#L350) `run(argv, *, cwd, scratch, readonly, env, log, timeout=1800, directory_metadata=(), fixture_root=None, writable_cwd=False, metrics=None)`
  - Launches an owned suspended process, attaches its job and waits within the deadline.
  - Launch suspended, attach a non-breakaway job, and wait within a deadline.
  - Calls include `time.monotonic`, `ctypes.c_size_t`, `k.InitializeProcThreadAttributeList`, `ctypes.create_string_buffer`, `ctypes.cast`, `cwd.is_relative_to`, `scratch.is_dir`, `cwd.is_dir`, `msvcrt.get_osfhandle`.
  - Explicit exceptions include `RuntimeError`, `TimeoutError`, `ValueError`, `ctypes.WinError`.

<a id="supervisor-migrate-state-py"></a>
## [supervisor/migrate_state.py](../../supervisor/migrate_state.py)

Copies and validates a quiescent state checkpoint for migration while preserving the prior state.

Source description: Copy a quiescent v1 state to a new directory and add governance metadata.

- [11–16](../../supervisor/migrate_state.py#L11) `sha(path)`
  - Calls include `hashlib.sha256`, `h.hexdigest`, `path.open`, `h.update`, `f.read`, `iter`.
- [19–26](../../supervisor/migrate_state.py#L19) `inventory(root)`
  - Calls include `root.rglob`, `path.is_symlink`, `path.is_file`, `path.is_junction`, `path.relative_to`, `ValueError`, `sha`, `hasattr`.
  - Explicit exceptions include `ValueError`.
- [29–49](../../supervisor/migrate_state.py#L29) `check_quiescent(root, include_yield=False)`
  - Calls include `agency.read_state`, `root.rglob`, `state.get`, `json.loads`, `path.read_text`, `ValueError`.
  - Explicit exceptions include `ValueError`.
- [52–121](../../supervisor/migrate_state.py#L52) `migrate(source, destination, *, reset_yield=False, interrupt=lambda: None)`
  - Calls include `destination.exists`, `destination.with_name`, `stage.exists`, `files.items`, `gov.append`, `control.exists`, `gov.atomic`, `source.is_relative_to`, `destination.is_relative_to`.
  - Explicit exceptions include `ValueError`.
- [124–160](../../supervisor/migrate_state.py#L124) `validate_migrated(root, *, new_receipt=None)`
  - Verify the untouched imported checkpoint before a new owner adopts it.
  - Calls include `json.loads`, `gov.read_events`, `files.items`, `plan.get`, `allowed.add`, `gov.digest`, `path.exists`, `original.read_text`, `path.resolve`.
  - Explicit exceptions include `ValueError`.

<a id="supervisor-policy-evolution-py"></a>
## [supervisor/policy_evolution.py](https://github.com/benamatic/supervisor/blob/v0.3.13/supervisor/policy_evolution.py)

Trusted policy registry. All proposals are data and have no execution authority.

- [24–25](https://github.com/benamatic/supervisor/blob/v0.3.13/supervisor/policy_evolution.py#L24) `incumbent()`
- [28–34](https://github.com/benamatic/supervisor/blob/v0.3.13/supervisor/policy_evolution.py#L28) `context_history(history, settings)`
  - Calls include `row.get`, `gov.digest`.
- [37–54](https://github.com/benamatic/supervisor/blob/v0.3.13/supervisor/policy_evolution.py#L37) `proposal(parent, changes, rationale, evidence, metric)`
  - Calls include `BOUNDS.items`, `gov.digest`, `ValueError`.
  - Explicit exceptions include `ValueError`.
- [57–65](https://github.com/benamatic/supervisor/blob/v0.3.13/supervisor/policy_evolution.py#L57) `validate_candidate(candidate, parent)`
  - Calls include `ValueError`, `proposal`.
  - Explicit exceptions include `ValueError`.
- [68–75](https://github.com/benamatic/supervisor/blob/v0.3.13/supervisor/policy_evolution.py#L68) `critic_check(critic, proposer_id, critic_id)`
  - Calls include `ValueError`.
  - Explicit exceptions include `ValueError`.
- [78–82](https://github.com/benamatic/supervisor/blob/v0.3.13/supervisor/policy_evolution.py#L78) `initial()`
  - Calls include `incumbent`.
- [93–113](https://github.com/benamatic/supervisor/blob/v0.3.13/supervisor/policy_evolution.py#L93) `load(root)`
  - Calls include `json.loads`, `state.get`, `path.exists`, `path.read_text`, `policy.get`, `canary.get`, `initial`, `ValueError`, `validate_candidate`.
  - Explicit exceptions include `ValueError`.
- [116–118](https://github.com/benamatic/supervisor/blob/v0.3.13/supervisor/policy_evolution.py#L116) `save(root, state, event)`
  - Calls include `gov.atomic`, `gov.utc`, `Path`.
- [121–123](https://github.com/benamatic/supervisor/blob/v0.3.13/supervisor/policy_evolution.py#L121) `active(root)`
  - Calls include `load`.
- [126–129](https://github.com/benamatic/supervisor/blob/v0.3.13/supervisor/policy_evolution.py#L126) `due(root)`
  - Calls include `state.get`, `load`.
- [132–135](https://github.com/benamatic/supervisor/blob/v0.3.13/supervisor/policy_evolution.py#L132) `evidence(root)`
  - Calls include `gov.read_events`.
- [138–144](https://github.com/benamatic/supervisor/blob/v0.3.13/supervisor/policy_evolution.py#L138) `begin_review(root)`
  - Calls include `state.get`, `load`, `save`, `due`, `ValueError`.
  - Explicit exceptions include `ValueError`.
- [147–149](https://github.com/benamatic/supervisor/blob/v0.3.13/supervisor/policy_evolution.py#L147) `no_change(root, reason)`
  - Calls include `load`, `save`.
- [152–176](https://github.com/benamatic/supervisor/blob/v0.3.13/supervisor/policy_evolution.py#L152) `review(root, candidate, critic, proposer_id, critic_id, *, environment='live')`
  - Run the trusted evaluator. The caller holds the supervisor ownership lock.
  - Calls include `evaluation.compare`, `load`, `validate_candidate`, `critic_check`, `save`, `ValueError`, `evidence`.
  - Explicit exceptions include `ValueError`.
- [179–194](https://github.com/benamatic/supervisor/blob/v0.3.13/supervisor/policy_evolution.py#L179) `activate(root, version, *, environment, quiescent, enabled=False)`
  - Calls include `evaluation.compare`, `load`, `validate_candidate`, `save`, `ValueError`.
  - Explicit exceptions include `ValueError`.
- [205–227](https://github.com/benamatic/supervisor/blob/v0.3.13/supervisor/policy_evolution.py#L205) `completed(root, attempt_id, *, accepted, safe, quiescent)`
  - Calls include `e.get`, `gov.utc`, `load`, `save`, `ValueError`.
  - Explicit exceptions include `ValueError`.
- [230–243](https://github.com/benamatic/supervisor/blob/v0.3.13/supervisor/policy_evolution.py#L230) `rollback(root, *, quiescent)`
  - Calls include `state.get`, `load`, `save`, `ValueError`.
  - Explicit exceptions include `ValueError`.

<a id="supervisor-project-runner-py"></a>
## [supervisor/project_runner.py](../../supervisor/project_runner.py)

Validates project profiles and executes checks in disposable copies with pinned runtimes and trusted protected assertions.

Source description: Run one supervisor-selected project check in an isolated disposable copy.

- [27–33](../../supervisor/project_runner.py#L27) `verify_inventory(root, manifest, expected)`
  - Calls include `_verify_inventory`.
- [36–43](../../supervisor/project_runner.py#L36) `runtime(config)`
  - Calls include `config.get`, `spec.get`, `root.is_relative_to`, `verify_inventory`, `ValueError`, `Path`.
  - Explicit exceptions include `ValueError`.
- [46–51](../../supervisor/project_runner.py#L46) `executable(root, name)`
  - Calls include `path.is_file`, `path.is_relative_to`, `path.is_absolute`, `Path`, `ValueError`.
  - Explicit exceptions include `ValueError`.
- [54–64](../../supervisor/project_runner.py#L54) `check_configuration(config)`
  - Calls include `gov.digest`, `config.get`, `change_qa.mappings`, `sha`, `Path`.
- [67–141](../../supervisor/project_runner.py#L67) `validate(config)`
  - Checks runtime, suite, protected test identities and separation of trusted inputs from editable paths.
  - Calls include `approved_plan.verify_profile`, `config.get`, `check_artifacts.declarations`, `suite.get`, `tasks.is_relative_to`, `root.is_relative_to`, `protected.append`, `change_qa.mappings`, `trusted_roots.append`.
  - Explicit exceptions include `ValueError`.
- [144–147](../../supervisor/project_runner.py#L144) `selected_checks(config, requirement_ids=None)`
  - Calls include `check.get`.
- [150–155](../../supervisor/project_runner.py#L150) `protected_commands(config, requirement_ids=None)`
  - Calls include `arg.replace`, `check.get`, `selected_checks`.
- [192–202](../../supervisor/project_runner.py#L192) `protected_result(log, rule)`
  - Calls include `json.loads`, `line.startswith`, `log.read_text`, `ValueError`.
  - Explicit exceptions include `ValueError`.
- [205–219](../../supervisor/project_runner.py#L205) `check_files(stage, work, files, *, check_source=True)`
  - Calls include `files.items`, `work.rglob`, `p.is_file`, `p.relative_to`, `source.exists`, `copy.exists`, `copy.is_file`, `source.is_file`, `verify_plain_tree`.
  - Explicit exceptions include `ValueError`.
- [222–238](../../supervisor/project_runner.py#L222) `prepare_work(stage, work, files)`
  - Copies only inventoried candidate files into a fresh command workspace.
  - Copy only inventoried candidate files. Never inherit a previous command's workspace.
  - Calls include `work.mkdir`, `files.items`, `dest.parent.mkdir`, `shutil.copy2`, `inventory.count`, `source.is_file`, `dest.stat`, `check_files`, `verify_plain_tree`.
  - Explicit exceptions include `ValueError`.
- [241–247](../../supervisor/project_runner.py#L241) `verify_stage(stage, files)`
  - Calls include `files.items`, `path.exists`, `path.is_file`, `verify_plain_tree`, `relative_file`, `ValueError`, `sha`.
  - Explicit exceptions include `ValueError`.
- [250–260](../../supervisor/project_runner.py#L250) `test_count(log, pattern, minimum)`
  - A trusted runner must emit exactly one count matching the configured expression.
  - Calls include `re.finditer`, `log.read_text`, `ValueError`.
  - Explicit exceptions include `ValueError`.
- [263–269](../../supervisor/project_runner.py#L263) `classify_unittest_command(output, code)`
  - Calls include `unittest_observation.validate_command`.
- [272–448](../../supervisor/project_runner.py#L272) `_run(config, stem, timeout)`
  - Verifies the frozen QA plan and executes either protected assertions or the configured isolated command.
  - Calls include `json.loads`, `scratch.mkdir`, `config.get`, `check_artifacts.declarations`, `check_artifacts.prepare_inputs`, `isolated_worker.pending`, `gov.atomic`, `plan.get`, `stem.startswith`.
  - Explicit exceptions include `TimeoutError`, `ValueError`.
- [451–463](../../supervisor/project_runner.py#L451) `run(config, stem, timeout)`
  - Measures worker resources and updates the bound worker record.
  - Calls include `time.monotonic`, `json.loads`, `gov.atomic`, `inventory.measure`, `record_path.read_text`, `record.get`, `Path`, `_run`, `round`.
- [466–508](../../supervisor/project_runner.py#L466) `main()`
  - Calls include `argparse.ArgumentParser`, `parser.add_argument`, `parser.add_mutually_exclusive_group`, `selection.add_argument`, `parser.parse_args`, `time.monotonic`, `gov.atomic`, `args.stems.split`, `inventory.measure`.
  - Explicit exceptions include `TimeoutError`, `ValueError`.

<a id="supervisor-protected-assertions-py"></a>
## [supervisor/protected_assertions.py](../../supervisor/protected_assertions.py)

Parses a restricted unittest assertion grammar and evaluates literal assertions against isolated candidate command results.

Source description: Interpret generated blackbox checks as data without executing Python source.

- [12–86](../../supervisor/protected_assertions.py#L12) `parse(source, classname, method)`
  - Accepts the restricted literal command and assertion grammar used by generated checks.
  - Accept only literal candidate commands and assertions of their results.
  - Calls include `ast.parse`, `steps.append`, `ast.literal_eval`, `observed.add`, `ast.dump`, `commands.keys`, `require`, `map`, `ValueError`.
  - Explicit exceptions include `ValueError`.
- [89–92](../../supervisor/protected_assertions.py#L89) `describe(value)`
  - Bound diagnostic values; the trusted unittest verdict records success.
- [95–127](../../supervisor/protected_assertions.py#L95) `run(steps, check, observations=None)`
  - Evaluates parsed assertions using the isolated candidate callback and trusted host comparisons.
  - Use fixed host operations and the isolated candidate callback.
  - Calls include `unittest.TestCase`, `observed.strip`, `observations.append`, `describe`, `check`, `value`, `getattr`, `operand`.

<a id="supervisor-protected-blackbox-py"></a>
## [supervisor/protected_blackbox.py](../../supervisor/protected_blackbox.py)

Runs approved protected test identities in the trusted host, recording candidate calls and assertion outcomes.

Source description: Trusted host-side assertions against separately isolated candidate commands.

- [13–20](../../supervisor/protected_blackbox.py#L13) **ProtectedResult**
  - [14–16](../../supervisor/protected_blackbox.py#L14) `__init__(self, *args, **kwargs)`
  - [18–20](../../supervisor/protected_blackbox.py#L18) `addSuccess(self, test)`
    - Calls include `self.successes.append`.
- [23–95](../../supervisor/protected_blackbox.py#L23) `run_suite(root, expected, execute, *, restricted=False, sources=None)`
  - Runs the exact expected protected identities and records candidate calls and assertion outcomes.
  - Interpret generated checks, or load explicitly operator-owned Python suites.
  - Calls include `sys.modules.get`, `unittest.TestSuite`, `io.StringIO`, `result.wasSuccessful`, `stream.write`, `identity.split`, `suite.addTest`, `sys.modules.pop`, `calls.values`.
  - Explicit exceptions include `ValueError`.

<a id="supervisor-qa-coverage-py"></a>
## [supervisor/qa_coverage.py](../../supervisor/qa_coverage.py)

Builds and validates the final criterion-level evidence index, including native receipts.

Source description: Final oversight proof construction and validation. All reads are supervisor-owned.

- [11–54](../../supervisor/qa_coverage.py#L11) `add_native(cfg, root, checkpoint, index, rows)`
  - Extend the final index using only independently verified approved native plans.
  - Calls include `by_id.get`, `covered.add`, `p.get`, `row.get`, `m.verify`, `hashlib.sha256`, `item.update`, `path.read_bytes`, `check.get`.
  - Explicit exceptions include `ValueError`.
- [57–209](../../supervisor/qa_coverage.py#L57) `build(a, cfg, root, state, ledger, checkpoint, gate)`
  - Checks the accepted verification receipt and constructs the exact per-requirement proof index.
  - Calls include `routed.applicable`, `definitions.items`, `json.loads`, `cfg.get`, `validation.get`, `gov.digest`, `definition.get`, `receipt_path.read_text`, `summary.read_text`.
  - Explicit exceptions include `ValueError`.
- [212–224](../../supervisor/qa_coverage.py#L212) `normalize_review(criteria, index)`
  - Removes extra annotations only when all required proof keys occur exactly once.
  - Discard filename annotations only when all required proof keys were supplied.
  - Calls include `criterion.get`, `re.fullmatch`.
- [227–249](../../supervisor/qa_coverage.py#L227) `validate(criteria, index, ids=None)`
  - Requires a complete criterion verdict and the exact indexed proof identities.
  - Require exactly the approved proofs for each requested criterion.
  - Calls include `gov.digest`, `c.get`, `proofs.values`, `proofs.items`, `ValueError`.
  - Explicit exceptions include `ValueError`.

<a id="supervisor-qa-oversight-py"></a>
## [supervisor/qa_oversight.py](../../supervisor/qa_oversight.py)

Schedules independent audits, triages reproduced findings and checks the release binding against current evidence.

Source description: Checkpoint-bound independent oversight. Only the coordinator writes scheduling state.

- [27–29](../../supervisor/qa_oversight.py#L27) `owned_cycle(root)`
  - Calls include `_jobs.get`, `Path`.
- [32–56](../../supervisor/qa_oversight.py#L32) `policy(cfg)`
  - Calls include `cfg.get`, `p.setdefault`, `ValueError`.
  - Explicit exceptions include `ValueError`.
- [59–72](../../supervisor/qa_oversight.py#L59) `high_risk(cfg, paths)`
  - Operator-controlled classification of actual changed paths.
  - Calls include `path.replace`, `fnmatch.fnmatchcase`, `pattern.lower`, `policy`.
- [75–79](../../supervisor/qa_oversight.py#L75) `reserve_review(cfg, task)`
  - Calls include `task.get`, `p.endswith`, `policy`, `high_risk`.
- [82–88](../../supervisor/qa_oversight.py#L82) `review_gate(cfg)`
  - Calls include `gov.digest`, `routed.gate_identity`, `template.read_text`, `schema.read_text`, `Path`, `policy`.
- [91–100](../../supervisor/qa_oversight.py#L91) `completion_binding(cfg, ledger, checkpoint)`
  - Bind a completion review to the operator inputs and the delivered floor.
  - Calls include `gov.digest`, `cfg.get`, `ledger.get`, `hashlib.sha256`, `review_gate`, `Path`.
- [102–113](../../supervisor/qa_oversight.py#L102) `initialize(state, current)`
  - Calls include `q.get`, `ValueError`.
  - Explicit exceptions include `ValueError`.
- [116–122](../../supervisor/qa_oversight.py#L116) `accepted(state, checkpoint, files, task, seconds)`
  - Calls include `task.get`.
- [125–146](../../supervisor/qa_oversight.py#L125) `record_inline(root, state, cycle)`
  - Account for mandatory high-risk reviews alongside background audit usage.
  - Calls include `gov.attempt_events`, `q.setdefault`, `e.get`, `datetime.fromisoformat`, `usage.append`, `starts.get`.
- [149–171](../../supervisor/qa_oversight.py#L149) `triggers(cfg, q, current, *, complete=False, request=None, gate=None)`
  - Calls include `q.get`, `reasons.append`, `last.get`, `policy`.
- [174–177](../../supervisor/qa_oversight.py#L174) `applicable_finding(finding, files, definitions)`
  - Calls include `files.get`, `gov.digest`.
- [180–187](../../supervisor/qa_oversight.py#L180) `blocked_paths(q, paths, files, definitions)`
  - Calls include `q.get`, `p.endswith`, `f.startswith`, `applicable_finding`.
- [190–205](../../supervisor/qa_oversight.py#L190) `finding_record(raw, checkpoint, files, definitions)`
  - Calls include `gov.digest`, `ValueError`.
  - Explicit exceptions include `ValueError`.
- [208–214](../../supervisor/qa_oversight.py#L208) `refresh_findings(q, files, definitions)`
  - Calls include `f.get`, `q.get`, `applicable_finding`.
- [217–231](../../supervisor/qa_oversight.py#L217) `recover(root, state)`
  - A previous process cannot be assumed to have completed its audit.
  - Calls include `state.get`, `q.get`, `json.loads`, `gov.attempt_state`, `gov.finish`, `ValueError`, `Path`.
  - Explicit exceptions include `ValueError`.
- [234–235](../../supervisor/qa_oversight.py#L234) `request_path(root)`
  - Calls include `Path`.
- [238–239](../../supervisor/qa_oversight.py#L238) `request(root)`
  - Calls include `gov.atomic`, `gov.utc`, `uuid.uuid4`, `request_path`.
- [242–244](../../supervisor/qa_oversight.py#L242) `requested(root)`
  - Calls include `path.exists`, `json.loads`, `path.read_text`, `request_path`.
- [247–564](../../supervisor/qa_oversight.py#L247) `_worker(a, cfg, root, cycle, active, current, context, stop, available_definitions)`
  - Write only audit artifacts. Never mutate coordinator state or canonical source.
  - Calls include `time.time`, `gov.atomic`, `a.stage_config`, `a.check_unchanged`, `cfg.get`, `a.sha_file`, `result.get`, `a.identity`, `active.get`.
  - Explicit exceptions include `ValueError`.
- [567–633](../../supervisor/qa_oversight.py#L567) `_context(q, ledger, current, reasons, state, cfg)`
  - Calls include `routed.applicable`, `project_runner.selected_checks`, `cfg.get`, `change_qa.select`, `change_qa.policy`, `previous.get`, `q.get`, `ids.update`, `policy_data.get`.
- [636–722](../../supervisor/qa_oversight.py#L636) `admit_finding(a, cfg, root, state, q, finding, current, reproduced, cycle, definitions)`
  - Checks reproduced evidence and approved scope before admitting a repair.
  - Admit only an exactly reproduced failure within an approved task's scope.
  - Calls include `row.get`, `json.loads`, `state.setdefault`, `pending.items`, `gov.append`, `tasks.get`, `a.identity`, `routed.gate_identity`, `reproduced.values`.
  - Explicit exceptions include `ValueError`.
- [725–932](../../supervisor/qa_oversight.py#L725) `tick(a, cfg, root, state, current, stop, *, complete=False)`
  - Consumes completed audit artifacts, schedules eligible reviews and coordinates final coverage.
  - Poll and schedule at coordinator boundaries. Worker never writes state.json.
  - Calls include `ledger.get`, `_jobs.get`, `gov.digest`, `a.create_cycle`, `a.current_policy`, `gov.contract`, `a.write_json`, `gov.transition`, `threading.Event`.
  - Explicit exceptions include `ValueError`.
- [935–948](../../supervisor/qa_oversight.py#L935) `shutdown(a, cfg, root, state, *, drain=False)`
  - Calls include `_jobs.pop`, `time.monotonic`, `a.write_json`, `a.snapshot`, `state.get`, `q.get`, `tick`, `Path`.
- [951–1041](../../supervisor/qa_oversight.py#L951) `release_check(a, cfg, root, state)`
  - Recomputes current source, ledger and evidence bindings without running models or tests.
  - Read-only release gate against the live source, ledger and pinned QA evidence.
  - Calls include `a.snapshot`, `a.identity`, `json.loads`, `cfg.get`, `routed.gate_identity`, `state.get`, `ledger_path.is_file`, `ledger_path.read_text`, `routed.requirements`.
- [1044–1076](../../supervisor/qa_oversight.py#L1044) `view(state, now=None)`
  - Calls include `state.get`, `q.get`, `last.get`, `tokens.items`, `r.get`, `time.time`, `f.get`, `datetime.fromisoformat`.

<a id="supervisor-retention-py"></a>
## [supervisor/retention.py](../../supervisor/retention.py)

Prunes eligible disposable stage content according to retention policy while retaining evidence and unsafe-to-remove boundaries.

Source description: Opt-in cleanup of supervisor-owned disposable workspaces.

- [14–88](../../supervisor/retention.py#L14) `prune(root, state, keep)`
  - Calls include `state.get`, `runs.iterdir`, `referenced.add`, `t.get`, `cycle.is_symlink`, `json.loads`, `candidates.append`, `evidence.is_dir`, `evidence.iterdir`.
  - Explicit exceptions include `ValueError`.

<a id="supervisor-routed-py"></a>
## [supervisor/routed.py](../../supervisor/routed.py)

Selects integration and break-fix tasks, synchronizes requirement revisions, admits reproduced repairs and runs routed cycles.

Source description: Serial engineering routing, linked repair admission and requirement verification.

- [11–12](../../supervisor/routed.py#L11) `enabled(cfg)`
  - Calls include `cfg.get`.
- [15–42](../../supervisor/routed.py#L15) `offered(cfg, state, tasks, *, accepted_dependencies=None)`
  - Merges approved tasks and admitted repairs, excludes unresolved prerequisites and orders eligible work.
  - Only the supervisor admits proposals; dependencies refer to accepted task IDs.
  - Calls include `pending.values`, `repair.get`, `seen.add`, `parents.get`, `task.get`, `result.append`, `t.get`, `state.get`, `state.setdefault`.
  - Explicit exceptions include `ValueError`.
- [45–49](../../supervisor/routed.py#L45) `fair_order(state, tasks)`
  - Bound consecutive dispatches while both queues have eligible work.
  - Calls include `state.get`, `tasks.sort`, `dispatch.get`, `task.get`.
- [52–56](../../supervisor/routed.py#L52) `record_dispatch(state, task)`
  - Calls include `task.get`, `state.get`, `previous.get`.
- [59–75](../../supervisor/routed.py#L59) `synchronize_task_revisions(state, signatures)`
  - Keep retry budgets attached to the operator's exact task revision.
  - Calls include `state.setdefault`, `signatures.items`, `revisions.setdefault`, `history.pop`, `restored.get`.
- [78–91](../../supervisor/routed.py#L78) `gate_identity(cfg)`
  - Calls include `cfg.get`, `project_runner.check_configuration`, `gov.digest`, `approved_plan.verify_profile`, `gate_identity`.
- [94–95](../../supervisor/routed.py#L94) `requirement_ids(task)`
  - Calls include `task.get`.
- [98–198](../../supervisor/routed.py#L98) `requirements(cfg, root, task=None, *, current=None, persist=True, planned_tasks=None, retained_ids=())`
  - Synchronizes versioned definitions, retains historical definitions and invalidates stale verification.
  - Synchronize definitions, preserving the delivered regression floor.
  - Calls include `ledger.setdefault`, `definitions.items`, `cfg.get`, `path.exists`, `json.loads`, `gov.digest`, `state.get`, `lifecycle.setdefault`, `incoming.items`.
  - Explicit exceptions include `ValueError`.
- [201–205](../../supervisor/routed.py#L201) `lifecycle_summary(ledger)`
- [208–211](../../supervisor/routed.py#L208) `applicable(ledger, ids)`
  - Calls include `entry.get`.
- [214–222](../../supervisor/routed.py#L214) `record_verification(root, ledger, candidate, evidence, passed, ids, gate=None)`
  - Updates the applicable requirement floor using candidate and gate-bound evidence.
  - Calls include `gov.atomic`, `gov.digest`, `applicable`.
- [228–229](../../supervisor/routed.py#L228) `behavioral_failure(row)`
  - Calls include `row.get`.
- [232–235](../../supervisor/routed.py#L232) `check_artifacts(row)`
  - Result artifacts recorded by the trusted command runner.
  - Calls include `row.get`, `call.get`.
- [238–242](../../supervisor/routed.py#L238) `check_summaries(a, cycle)`
  - Calls include `path.is_file`, `a.load_json`.
- [245–254](../../supervisor/routed.py#L245) `failed_check(a, group, row)`
  - An opaque command failure or a named failing protected assertion.
  - Calls include `row.get`, `a.load_json`, `behavioral_failure`, `Path`.
- [257–271](../../supervisor/routed.py#L257) `cited_failures(a, checks, citations)`
  - Resolve reviewer citations against actual failed check results.
  - Calls include `checks.get`, `behavioral_failure`, `failed_check`, `check_artifacts`.
- [274–282](../../supervisor/routed.py#L274) `within_scope(a, scope, parent)`
  - Calls include `a.safe_relative`, `name.endswith`, `name.rstrip`, `a.scoped`, `entry.endswith`, `name.startswith`.
- [285–314](../../supervisor/routed.py#L285) `verified_discovery(a, task, finding, cycle_dir, base, target, *, fixture=False)`
  - Check assignment scope and bind citations to recorded check evidence.
  - Calls include `finding.get`, `a.sha_file`, `a.load_json`, `a.identity`, `allowed.keys`, `check_summaries`, `ValueError`, `within_scope`, `check_artifacts`.
  - Explicit exceptions include `ValueError`.
- [317–331](../../supervisor/routed.py#L317) `approved_repair_binding(cfg, task, finding)`
  - Automatic repairs inherit approved criteria; findings are diagnostic evidence.
  - Calls include `finding.get`, `cfg.get`, `dict.fromkeys`, `check.get`, `json.loads`, `definitions.keys`, `ValueError`, `requirement_ids`, `Path`.
  - Explicit exceptions include `ValueError`.
- [334–364](../../supervisor/routed.py#L334) `admit_repair(a, root, state, task, finding, cycle_dir, base, target, *, fixture=False, cfg=None)`
  - Admits a scoped repair only after matching the finding to reproduced evidence.
  - Calls include `gov.atomic`, `state.setdefault`, `gov.digest`, `a.sha_file`, `a.identity`, `a.task_signature`, `task.get`, `repair.update`, `gov.append`.
- [367–372](../../supervisor/routed.py#L367) `canonical_check_identity(a, cycle, finding)`
  - Calls include `ValueError`, `check_summaries`, `cited_failures`.
  - Explicit exceptions include `ValueError`.
- [375–397](../../supervisor/routed.py#L375) `admit_canonical(a, root, state, task, finding, base, cycle_dir=None, *, cfg=None)`
  - Calls include `state.setdefault`, `gov.append`, `gov.atomic`, `gov.digest`, `task.get`, `a.identity`, `a.task_signature`, `finding.get`, `verified_discovery`.
  - Explicit exceptions include `ValueError`.
- [400–402](../../supervisor/routed.py#L400) `same_failed_check(expected, observed)`
- [405–416](../../supervisor/routed.py#L405) `repair_check_passed(a, expected, checks)`
  - Calls include `row.get`, `checks.get`, `a.load_json`, `record.get`, `Path`.
- [419–485](../../supervisor/routed.py#L419) `reproduce_checks(a, cfg, state, root, base, task, checks, required, stop, provenance)`
  - Runs selected failed behaviors against a clean baseline before allowing a canonical repair.
  - Run named failed behaviors once on a clean copy of the current baseline.
  - Calls include `a.create_cycle`, `a.write_json`, `a.make_stage`, `a.stage_config`, `a.sha_file`, `a.identity`, `a.run_checks`, `a.Rejected`, `cfg.get`.
  - Explicit exceptions include `ValueError`, `a.Rejected`.
- [488–517](../../supervisor/routed.py#L488) `reproduce_canonical(a, cfg, state, root, cycle_dir, base, target, task, findings, checks, required, should_stop)`
  - Compare independently cited failures to the accepted baseline.
  - Calls include `a.identity`, `a.Rejected`, `reproduce_checks`, `admit_canonical`, `cited_failures`, `same_failed_check`.
  - Explicit exceptions include `a.Rejected`.
- [520–552](../../supervisor/routed.py#L520) `restore_lineage(a, cfg, root, stage, base, task)`
  - Calls include `task.get`, `lineage.get`, `a.snapshot`, `a.identity`, `a.Rejected`, `a.load_json`, `a.stage_config`, `gov.atomic`, `cycle.is_dir`.
  - Explicit exceptions include `ValueError`, `a.Rejected`.
- [554–579](../../supervisor/routed.py#L554) `reapply_inventory(a, cfg, stage, base, original, parent, parent_stage, scope)`
  - Recreate scoped content changes against the latest canonical inventory.
  - Calls include `a.changed_files`, `a.snapshot`, `a.safe_path`, `a.stage_config`, `a.Rejected`, `a.scoped`, `dst.unlink`, `dst.parent.mkdir`, `shutil.copy2`.
  - Explicit exceptions include `a.Rejected`.
- [582–588](../../supervisor/routed.py#L582) `qa_budget(required_count, *, investigation=False, engineering=True, proposal=False, review=True)`
  - Reserve one transient retry in addition to every mandatory review batch.
  - Calls include `ValueError`.
  - Explicit exceptions include `ValueError`.
- [591–1184](../../supervisor/routed.py#L591) `run(a, cfg, state, root, cycle_dir, base, packet, should_stop)`
  - Builds the task contract and requirement index, executes or consumes a proposal, then validates the current candidate.
  - Calls include `qa_oversight.reserve_review`, `a.failure_count`, `task.get`, `a.write_json`, `concurrent_engineers.consume`, `a.stage_config`, `packet.get`, `required.items`, `a.check_reference_revisions`.
  - Explicit exceptions include `Interrupted`, `a.Rejected`.

<a id="supervisor-runner-py"></a>
## [supervisor/runner.py](../../supervisor/runner.py)

Owns process trees, deadlines, cancellation and output capture for invoked commands.

Source description: Own subprocess trees for the duration of a foreground agency operation.

- [13–14](../../supervisor/runner.py#L13) **Interrupted**
- [169–215](../../supervisor/runner.py#L169) **OwnedProcess**
  - [170–191](../../supervisor/runner.py#L170) `__init__(self, argv, *, cwd, stdin, stdout, stderr, env=None)`
    - Calls include `subprocess.Popen`, `k.CreateJobObjectW`, `k.SetInformationJobObject`, `k.CloseHandle`, `ctypes.byref`, `ctypes.sizeof`, `checked`, `ExtendedLimits`, `WindowsProcess`.
  - [193–202](../../supervisor/runner.py#L193) `terminate(self)`
    - Calls include `os.killpg`, `k.TerminateJobObject`, `checked`.
  - [204–215](../../supervisor/runner.py#L204) `close(self)`
    - Calls include `k.CloseHandle`, `self.terminate`, `self.process.poll`, `self.process.wait`, `self.process.close_handle`.
- [218–245](../../supervisor/runner.py#L218) `run_owned(argv: list[str], *, cwd: Path, stdin_path: Path | None, stdout_path: Path, stderr_path: Path, env: dict | None, should_stop: Callable[[], bool], timeout: float | None=None)`
  - Run one owned process tree, preserving output even when interrupted.
  - Calls include `contextlib.ExitStack`, `stack.enter_context`, `time.monotonic`, `stdout_path.open`, `stderr_path.open`, `owner.close`, `stdin_path.open`, `owner.process.poll`, `time.sleep`.
  - Explicit exceptions include `Interrupted`, `TimeoutError`, `ValueError`.

<a id="supervisor-unittest-observation-py"></a>
## [supervisor/unittest_observation.py](../../supervisor/unittest_observation.py)

Parses verbose unittest results and checks that previously passing identities remain passing.

Source description: Conservative observations of verbose Python unittest runs.

- [9–18](../../supervisor/unittest_observation.py#L9) `validate_command(text, exit_code)`
  - Validate ordinary verbose unittest completion without admitting exceptions.
  - Calls include `SUMMARY.findall`, `re.search`, `re.findall`, `ValueError`.
  - Explicit exceptions include `ValueError`.
- [21–27](../../supervisor/unittest_observation.py#L21) `command_summary(text)`
  - Report unittest's own totals, including skips and expected failures.
  - Calls include `SUMMARY.findall`, `re.findall`.
- [30–33](../../supervisor/unittest_observation.py#L30) `supported(argv)`
  - Calls include `argv.index`.
- [36–72](../../supervisor/unittest_observation.py#L36) `parse(text, exit_code)`
  - Calls include `ROW.findall`, `SUMMARY.findall`, `HEADER.findall`, `HEADER.finditer`, `re.search`, `name.endswith`, `HEADER.sub`, `re.split`, `match.end`.
  - Explicit exceptions include `ValueError`.
- [75–82](../../supervisor/unittest_observation.py#L75) `permits(previous, observed, *, complete=False)`
  - Previously passing tests cannot disappear or regress.
  - Calls include `previous.get`, `observed.get`, `old_types.get`, `new_types.get`.

<a id="supervisor-verification-py"></a>
## [supervisor/verification.py](../../supervisor/verification.py)

Validates verification fidelity metadata and decides when native journeys need fresh execution.

Source description: Optional approved descriptions of what each check actually observes.

- [7–18](../../supervisor/verification.py#L7) `validate(value, native=False)`
  - Calls include `d.strip`, `ValueError`.
  - Explicit exceptions include `ValueError`.
- [21–45](../../supervisor/verification.py#L21) `native_selection(check, impact, protected, final=False, only=None)`
  - Defer clearly unaffected journeys until final acceptance.
  - Calls include `check.get`, `impact.get`, `rule.get`, `path_matches`.
