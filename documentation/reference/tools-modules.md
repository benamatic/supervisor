# Onboarding and operator tools

Source-linked interface inventory. Signatures and call names are taken from the inspected working tree. Calls are static references and may include conditional paths. See [architecture](../architecture.md) for flow and [contracts](contracts.md) for authority and data boundaries.

<a id="tools-adoption-py"></a>
## [tools/adoption.py](../../tools/adoption.py)

Records resumable intake, fingerprints source and evidence, coordinates independent plan review and launches delegated execution.

Source description: Host-owned, resumable intake for delegated brief and existing-project planning.

- [27–28](../../tools/adoption.py#L27) `encoded(value)`
  - Calls include `json.dumps`.
- [31–32](../../tools/adoption.py#L31) `digest(data)`
  - Calls include `hashlib.sha256`.
- [35–36](../../tools/adoption.py#L35) `load(path)`
  - Calls include `json.loads`, `path.read_text`.
- [39–43](../../tools/adoption.py#L39) `save(path, value)`
  - Calls include `path.with_suffix`, `temp.write_text`, `os.replace`, `encoded`.
- [46–52](../../tools/adoption.py#L46) `plain_root(path)`
  - Calls include `path.resolve`, `part.lstat`, `stat.S_ISLNK`, `Path`, `ValueError`, `getattr`.
  - Explicit exceptions include `ValueError`.
- [55–58](../../tools/adoption.py#L55) `sensitive(name)`
  - Calls include `part.lower`, `p.startswith`, `p.endswith`, `Path`.
- [61–124](../../tools/adoption.py#L61) `inventory(source, source_excludes=None)`
  - Fingerprints the source and produces bounded redacted text excerpts after path checks.
  - Use the supervisor's exact source identity; expose only bounded text excerpts.
  - Calls include `adapter.validate_source_excludes`, `adapter.source_names`, `adapter.snapshot`, `adapter.checked_file`, `path.exists`, `name.lower`, `re.sub`, `path.lstat`, `path.open`.
  - Explicit exceptions include `ValueError`.
- [127–131](../../tools/adoption.py#L127) `input_record(path, limit=MAX_FILE)`
  - Calls include `path.is_file`, `path.read_bytes`, `path.stat`, `plain_root`, `sensitive`, `ValueError`, `digest`.
  - Explicit exceptions include `ValueError`.
- [134–139](../../tools/adoption.py#L134) `evidence_text(raw)`
  - Calls include `raw.decode`, `re.sub`.
- [142–188](../../tools/adoption.py#L142) `intake_evidence(state)`
  - Calls include `state.get`, `raw.decode`, `json.loads`, `matrix.get`, `row.get`, `adapter.checked_file`, `path.open`, `stream.read`, `inventory`.
  - Explicit exceptions include `ValueError`.
- [191–211](../../tools/adoption.py#L191) `layout(work, source, supervisor_root)`
  - Calls include `adapter.checkout_excludes`, `source.is_dir`, `work.is_relative_to`, `source.is_relative_to`, `agency.is_relative_to`, `profile.is_file`, `profile.stat`, `value.keys`, `plain_root`.
  - Explicit exceptions include `ValueError`.
- [214–257](../../tools/adoption.py#L214) `validate_provenance(plan, evidence)`
  - Checks every requirement's evidence, disposition, task ownership and supplied matrix IDs.
  - Calls include `plan.get`, `provenance.get`, `entries.items`, `approved_plan.render`, `item.get`, `evidence.get`, `t.get`, `adapter.excluded_source_path`, `task.get`.
  - Explicit exceptions include `ValueError`.
- [260–264](../../tools/adoption.py#L260) `evidence_refs(evidence)`
  - Calls include `evidence.get`, `sensitive`, `Path`.
- [267–285](../../tools/adoption.py#L267) `codex_request(prompt, context, schema=None)`
  - Fresh read-only Codex context containing only explicitly supplied evidence.
  - Calls include `tempfile.TemporaryDirectory`, `subprocess.run`, `schema_path.write_text`, `codex_access.command`, `shutil.which`, `Path`, `load`, `encoded`.
- [288–290](../../tools/adoption.py#L288) `propose(state, evidence, example, runtime=None, progress_path=None)`
  - Calls include `onboarding_plan.propose`.
- [293–296](../../tools/adoption.py#L293) **ReviewRejected**
  - [294–296](../../tools/adoption.py#L294) `__init__(self, result)`
    - Calls include `json.dumps`, `result.get`.
- [299–362](../../tools/adoption.py#L299) `revise_scope(state, evidence, plan, feedback, progress_path)`
  - Correct identified draft obligations while retaining authoritative IDs and valid rows.
  - Calls include `planning.obj`, `updates.items`, `planning.assemble`, `re.search`, `dict.fromkeys`, `planning.canonical_refs`, `planning.validate_row`, `existing.keys`, `evidence.get`.
  - Explicit exceptions include `ValueError`.
- [365–427](../../tools/adoption.py#L365) `review(state, evidence, plan, plan_hash, runtime=None)`
  - Obtains independent scope and assertion review for the exact plan hash.
  - Calls include `planning.register_references`, `planning.targeted_paths`, `planning.obj`, `result.get`, `row.get`, `state.get`, `plan.get`, `v.strip`, `reviewed.get`.
  - Explicit exceptions include `ReviewRejected`.
- [430–435](../../tools/adoption.py#L430) `compact_review_evidence(evidence, plan)`
  - Calls include `paths.update`, `onboarding_plan.compact_evidence`, `item.get`, `plan.get`.
- [438–488](../../tools/adoption.py#L438) `revise_assertions(state, evidence, plan, feedback)`
  - Calls include `feedback.get`, `planning.obj`, `plan.get`, `approved_plan.validate_check`, `validate_provenance`, `codex_request`, `ValueError`, `next`, `compact_review_evidence`.
  - Explicit exceptions include `ValueError`.
- [491–536](../../tools/adoption.py#L491) `commands_for(evidence)`
  - Calls include `evidence.get`, `n.endswith`, `re.search`, `re.fullmatch`, `p.as_posix`, `argv.extend`, `excerpts.items`, `excerpts.get`, `top.as_posix`.
  - Explicit exceptions include `ValueError`.
- [539–551](../../tools/adoption.py#L539) `discover_runtime()`
  - Prefer an existing user installation for Windows worker ACL grants.
  - Calls include `os.environ.get`, `Path.home`, `current.is_relative_to`, `candidates.extend`, `candidates.append`, `home.glob`, `p.resolve`, `next`, `Path`.
- [554–559](../../tools/adoption.py#L554) `run(host, work, args)`
  - Calls include `os.environ.get`, `os.path.normcase`, `Path.home`, `work.resolve`, `digest`, `Path`, `Lock`, `_run`.
- [562–584](../../tools/adoption.py#L562) `launch(host, a, state, progress, cycles=None)`
  - Verifies the delegated profile, runs serve and records the release-check outcome.
  - Calls include `config.get`, `approved_plan.verify_profile`, `subprocess.run`, `binding.get`, `load`, `save`, `ValueError`, `digest`, `Path`.
  - Explicit exceptions include `ValueError`.
- [587–857](../../tools/adoption.py#L587) `_run(host, work, args)`
  - Calls include `progress.exists`, `native_selection.exists`, `state.get`, `host.init`, `profile.exists`, `runtime_record.exists`, `host.dump`, `setup.append`, `plan_path.exists`.
  - Explicit exceptions include `ValueError`.

<a id="tools-benchmark-efficiency-py"></a>
## [tools/benchmark_efficiency.py](../../tools/benchmark_efficiency.py)

Measures synthetic journal and projection workloads for a bounded efficiency experiment.

Source description: Deterministic journal timings and explicitly modeled workload counts.

- [13–21](../../tools/benchmark_efficiency.py#L13) `journal(size)`
  - Calls include `tempfile.TemporaryDirectory`, `time.perf_counter`, `gov.append`, `Path`, `round`.
- [24–34](../../tools/benchmark_efficiency.py#L24) `projection(n, group_size=5)`
- [37–44](../../tools/benchmark_efficiency.py#L37) `main()`
  - Calls include `argparse.ArgumentParser`, `parser.add_argument`, `parser.parse_args`, `json.dumps`, `print`, `projection`, `journal`.

<a id="tools-benchmark-qa-py"></a>
## [tools/benchmark_qa.py](../../tools/benchmark_qa.py)

Compares synchronous and asynchronous QA using a deterministic model double and optional injected faults.

Source description: Compare QA policies on a disposable reporting pipeline using a deterministic model double.

- [38–123](../../tools/benchmark_qa.py#L38) `run(mode, fault=None)`
  - Calls include `tempfile.TemporaryDirectory`, `json.loads`, `cfg.update`, `config.write_text`, `control.write_text`, `time.perf_counter`, `subprocess.run`, `state.get`, `findings.extend`.
  - Explicit exceptions include `RuntimeError`.

<a id="tools-deploy-demo-py"></a>
## [tools/deploy_demo.py](../../tools/deploy_demo.py)

Deploys a verified local demo release from a recorded project configuration.

Source description: Deploy the verified checkpoint to an explicitly selected disposable folder.

- [19–100](../../tools/deploy_demo.py#L19) `run(config, destination)`
  - Calls include `a.config_from`, `destination.resolve`, `protected.extend`, `protected.append`, `cfg.get`, `a.ownership`, `a.read_state`, `a.snapshot`, `a.identity`.
  - Explicit exceptions include `ValueError`.
- [103–109](../../tools/deploy_demo.py#L103) `main()`
  - Calls include `argparse.ArgumentParser`, `parser.add_argument`, `parser.parse_args`, `json.dumps`, `print`, `run`.

<a id="tools-install-apple-node-py"></a>
## [tools/install_apple_node.py](../../tools/install_apple_node.py)

Installs an authorized Apple native node using the supplied enrollment bundle.

Source description: Install the optional Apple Silicon companion as a user LaunchAgent.

- [19–108](../../tools/install_apple_node.py#L19) `main()`
  - Calls include `argparse.ArgumentParser`, `parser.add_argument`, `parser.parse_args`, `args.root.resolve`, `root.mkdir`, `marker.write_text`, `json.loads`, `appium.mkdir`, `env.pop`.

<a id="tools-migrate-plan-py"></a>
## [tools/migrate_plan.py](../../tools/migrate_plan.py)

Migrates a quiescent profile to a separately reviewed plan while retaining evidence and the delivered floor.

Source description: Switch a quiescent profile to a separately approved compiled plan.

- [16–80](../../tools/migrate_plan.py#L16) `migrate(profile, workspace, fingerprint, allow_assertion_revision=False)`
  - Calls include `approved_plan.verify`, `agency.config_from`, `agency.ownership`, `agency.read_state`, `cfg.get`, `agency.load_json`, `manifest.exists`, `project_runner.validate`, `agency.write_json`.
  - Explicit exceptions include `ValueError`.

<a id="tools-native-companion-py"></a>
## [tools/native_companion.py](../../tools/native_companion.py)

Bundles or installs a native node and prepares platform smoke fixtures.

Source description: Prepare an enrollment bundle on the coordinator or install it on a trusted native host.

- [20–50](../../tools/native_companion.py#L20) `bundle(args)`
  - Calls include `out.exists`, `json.loads`, `args.root.resolve`, `tempfile.TemporaryDirectory`, `stage.mkdir`, `shutil.copytree`, `stage.replace`, `shutil.copyfile`, `shutil.ignore_patterns`.
  - Explicit exceptions include `ValueError`.
- [53–77](../../tools/native_companion.py#L53) `windows_fixture(root)`
  - Calls include `shutil.which`, `path.write_text`, `framework.is_file`, `run`, `ValueError`, `Path`.
  - Explicit exceptions include `ValueError`.
- [80–103](../../tools/native_companion.py#L80) `linux_fixture(root)`
  - Calls include `shutil.which`, `app.mkdir`, `run`, `ValueError`.
  - Explicit exceptions include `ValueError`.
- [106–158](../../tools/native_companion.py#L106) `ios_fixture(root)`
  - Calls include `receipt.exists`, `app.mkdir`, `artifact.unlink`, `json.loads`, `plistlib.dumps`, `r.get`, `receipt.read_text`, `run`, `next`.
  - Explicit exceptions include `ValueError`.
- [161–211](../../tools/native_companion.py#L161) `install(args)`
  - Calls include `json.loads`, `args.root.resolve`, `marker.write_text`, `keys.exists`, `shutil.copytree`, `marker.exists`, `root.iterdir`, `autostart.parent.mkdir`, `autostart.write_text`.
  - Explicit exceptions include `ValueError`.
- [214–233](../../tools/native_companion.py#L214) `main()`
  - Calls include `argparse.ArgumentParser`, `parser.add_argument`, `parser.parse_args`, `parser.error`, `bundle`, `install`.

<a id="tools-native-node-py"></a>
## [tools/native_node.py](../../tools/native_node.py)

Starts the native node listener with an operator configuration and optional stop marker.

Source description: Run the mutually authenticated companion on a dedicated testing node.


<a id="tools-native-setup-py"></a>
## [tools/native_setup.py](../../tools/native_setup.py)

Thin command entry point for native_qa.setup.

Source description: Initialize or inspect Supervisor's managed native QA infrastructure.


<a id="tools-native-static-smoke-py"></a>
## [tools/native_static_smoke.py](../../tools/native_static_smoke.py)

Smoke-checks the local static web browser runtime against controlled content.

Source description: Run a real, bounded standalone web build and browser smoke. Retains evidence.

- [14–59](../../tools/native_static_smoke.py#L14) `main()`
  - Calls include `argparse.ArgumentParser`, `parser.add_argument`, `parser.parse_args`, `args.evidence_root.resolve`, `root.mkdir`, `time.monotonic`, `root.exists`, `parser.error`, `tempfile.TemporaryDirectory`.

<a id="tools-native-web-smoke-py"></a>
## [tools/native_web_smoke.py](../../tools/native_web_smoke.py)

Smoke-checks container web infrastructure against a known fixture.

Source description: Local Playwright smoke. Results are diagnostic and cannot authorize release.

- [17–80](../../tools/native_web_smoke.py#L17) `main()`
  - Calls include `argparse.ArgumentParser`, `parser.add_argument`, `parser.parse_args`, `time.monotonic`, `subprocess.Popen`, `socket.socket`, `sock.bind`, `process.terminate`, `process.wait`.
  - Explicit exceptions include `RuntimeError`.

<a id="tools-onboard-py"></a>
## [tools/onboard.py](../../tools/onboard.py)

Selects the control workspace, initializes kickoff, handles discovery, approval and profile preparation.

Source description: Initialize and compile operator-approved agency plans without editing product source.

- [17–18](../../tools/onboard.py#L17) `read(p)`
  - Calls include `json.loads`, `p.read_text`.
- [20–23](../../tools/onboard.py#L20) `write(p, text)`
  - Calls include `p.parent.mkdir`, `p.open`, `f.write`.
- [25–26](../../tools/onboard.py#L25) `dump(p, obj)`
  - Calls include `json.dumps`, `write`.
- [28–42](../../tools/onboard.py#L28) `native_root(work, selected=None)`
  - Retain the installation choice across guided and delegated continuation.
  - Calls include `os.environ.get`, `selected.resolve`, `selection.exists`, `Path`, `ValueError`, `dump`, `read`.
  - Explicit exceptions include `ValueError`.
- [45–48](../../tools/onboard.py#L45) `project_control(source)`
  - Calls include `os.environ.get`, `hashlib.sha256`, `Path.home`, `os.path.normcase`, `source.resolve`, `Path`.
- [51–71](../../tools/onboard.py#L51) `select_workspace(args)`
  - Resolves the control workspace for current-root adoption or an existing kickoff.
  - Calls include `args.workspace.resolve`, `ROOT.is_relative_to`, `args.source.resolve`, `project_control`, `print`.
- [73–203](../../tools/onboard.py#L73) `init(work, create_product=True, mode=None, runtime=None)`
  - Calls include `a.mkdir`, `work.is_relative_to`, `runtime.resolve`, `ROOT.is_relative_to`, `ROOT.as_posix`, `guidance.exists`, `section.lstrip`, `guidance.read_text`, `record.exists`.
  - Explicit exceptions include `ValueError`.
- [205–228](../../tools/onboard.py#L205) `compile_plan(work, approved, runtime)`
  - Verifies the approved hash and writes deterministic compiled artifacts.
  - Calls include `progress.exists`, `approved_plan.render`, `out.exists`, `out.mkdir`, `artifacts.items`, `hashlib.sha256`, `state.get`, `adoption.intake_evidence`, `adoption.validate_provenance`.
  - Explicit exceptions include `ValueError`.
- [231–341](../../tools/onboard.py#L231) `prepare(work, runtime, source=None, commands=None, codex=None, static_root=None)`
  - Builds the preparation command with selected source, runtime and approved artifacts.
  - Calls include `progress.exists`, `approved_plan.verify`, `state.get`, `delegation.exists`, `subprocess.run`, `data.setdefault`, `native.update`, `native.setdefault`, `adoption.sensitive`.
  - Explicit exceptions include `ValueError`.
- [344–355](../../tools/onboard.py#L344) `doctor()`
  - Calls include `shutil.which`, `json.dumps`, `subprocess.run`, `results.get`, `print`.
- [357–411](../../tools/onboard.py#L357) `discovery_turn(work, answer)`
  - Run a read-only Codex turn and persist its structured response on the host.
  - Calls include `result.get`, `json.dumps`, `codex_access.command`, `tempfile.TemporaryDirectory`, `subprocess.run`, `approved_plan.render`, `shutil.which`, `read`, `print`.
  - Explicit exceptions include `ValueError`.
- [414–446](../../tools/onboard.py#L414) `structured_discovery(work, args)`
  - Calls include `adoption.codex_request`, `adoption.save`, `state.update`, `adoption.run`, `planning.obj`, `json.dumps`, `state.get`, `current.items`, `objective.strip`.
  - Explicit exceptions include `ValueError`.
- [449–513](../../tools/onboard.py#L449) `main()`
  - Calls include `argparse.ArgumentParser`, `p.add_argument`, `p.parse_args`, `p.error`, `os.environ.get`, `adoption.run`, `Path.cwd`, `progress.exists`, `args.commands_file.resolve`.
  - Explicit exceptions include `SystemExit`.

<a id="tools-onboarding-plan-py"></a>
## [tools/onboarding_plan.py](../../tools/onboarding_plan.py)

Extracts and preserves scope, requests ID-bound judgments, validates evidence and assembles executable plans.

Source description: Structured engineering judgments and deterministic onboarding plan assembly.

- [8–10](../../tools/onboarding_plan.py#L8) `obj(**fields)`
- [13–14](../../tools/onboarding_plan.py#L13) `array(item)`
- [17–18](../../tools/onboarding_plan.py#L17) `choice(*values)`
- [53–61](../../tools/onboarding_plan.py#L53) `matrix_requirements(evidence)`
  - Calls include `json.loads`, `matrix.get`, `json.dumps`, `row.items`.
- [64–83](../../tools/onboarding_plan.py#L64) `canonical_refs(refs, evidence)`
  - Resolve section anchors to their supplied document identities.
  - Calls include `adoption.evidence_refs`, `base.startswith`, `result.append`, `dict.fromkeys`, `ref.split`, `name.casefold`, `base.casefold`.
- [86–116](../../tools/onboarding_plan.py#L86) `compact_evidence(evidence, paths=())`
  - Calls include `excerpts.items`, `json.loads`, `json.JSONDecoder`, `name.lower`, `evidence.get`, `name.startswith`, `decoder.raw_decode`, `evidence.items`, `PurePosixPath`.
- [119–134](../../tools/onboarding_plan.py#L119) `register_references(state, evidence, refs)`
  - Load cited source files from the fingerprinted inventory, on demand.
  - Calls include `adapter.checked_file`, `path.read_bytes`, `adoption.evidence_text`, `adoption.digest`, `evidence.get`, `adoption.evidence_refs`, `ValueError`, `Path`.
  - Explicit exceptions include `ValueError`.
- [137–140](../../tools/onboarding_plan.py#L137) `judgment_contract(ids)`
  - Calls include `obj`.
- [143–158](../../tools/onboarding_plan.py#L143) `judgment_evidence(evidence, paths, batch)`
  - Calls include `json.loads`, `json.dumps`, `spec.splitlines`, `matrix.get`, `compact_evidence`.
- [161–167](../../tools/onboarding_plan.py#L161) `valid_scope(name, evidence)`
  - Calls include `p.is_absolute`, `adapter.excluded_source_path`, `evidence.get`, `PurePosixPath`.
- [170–194](../../tools/onboarding_plan.py#L170) `targeted_paths(state, evidence, batch, paths)`
  - Read a bounded set of inventoried source files relevant to this batch.
  - Calls include `word.lower`, `dict.fromkeys`, `adoption.sensitive`, `word.isdigit`, `p.lower`, `register_references`, `valid_scope`, `PurePosixPath`.
- [197–220](../../tools/onboarding_plan.py#L197) `check_for(row)`
  - Calls include `approved_plan.validate_check`, `verification.validate`, `lines.extend`, `lines.append`, `ValueError`.
  - Explicit exceptions include `ValueError`.
- [223–247](../../tools/onboarding_plan.py#L223) `native_check(row, task_id)`
  - Calls include `spec.get`, `guest_jobs.plan`, `native.plan`, `ValueError`, `valid_scope`.
  - Explicit exceptions include `ValueError`.
- [250–253](../../tools/onboarding_plan.py#L250) `native_app(spec)`
- [256–281](../../tools/onboarding_plan.py#L256) `validate_row(row, requirement, evidence, ids)`
  - Checks judgment identity, evidence references, scope, dependencies and executable or native checks.
  - Calls include `row.get`, `verification.validate`, `evidence.get`, `adoption.evidence_refs`, `ValueError`, `validate_app`, `check_for`, `native_check`, `native_app`.
  - Explicit exceptions include `ValueError`.
- [284–333](../../tools/onboarding_plan.py#L284) `assemble(state, requirements, rows, assumptions)`
  - Maps each requirement judgment to tasks, checks and provenance, preserving blocked live prerequisites.
  - Calls include `row.get`, `tasks.append`, `definitions.append`, `native_checks.append`, `state.get`, `dict.fromkeys`, `native_check`, `native_app`, `check_for`.
  - Explicit exceptions include `ValueError`.
- [336–351](../../tools/onboarding_plan.py#L336) `cycle_ids(rows)`
  - Calls include `active.append`, `active.pop`, `done.add`, `cycles.update`, `active.index`, `visit`.
- [354–551](../../tools/onboarding_plan.py#L354) `propose(state, evidence, runtime, request, progress_path, save, load)`
  - Resumes saved planning progress, extracts scope, obtains ID-bound judgments and assembles the plan.
  - Calls include `progress.setdefault`, `progress.get`, `progress_path.exists`, `state.get`, `evidence.get`, `progress.update`, `updates.items`, `changes.items`, `row.get`.
  - Explicit exceptions include `ValueError`.

<a id="tools-prepare-py"></a>
## [tools/prepare.py](../../tools/prepare.py)

Pins runtime and protected suite inventories and writes an operator-owned profile or migration profile.

Source description: Prepare an operator-owned project profile and pin a separately provisioned runtime.

- [14–18](../../tools/prepare.py#L14) `command_array(value)`
  - Calls include `json.loads`, `argparse.ArgumentTypeError`.
  - Explicit exceptions include `argparse.ArgumentTypeError`.
- [21–63](../../tools/prepare.py#L21) `migrate_profile(args)`
  - Create a sibling profile without changing the old profile or state.
  - Calls include `args.profile.resolve`, `args.output.resolve`, `json.loads`, `args.protected_suite.resolve`, `new.with_suffix`, `new.exists`, `old.read_text`, `config.get`, `args.protected_checks.read_text`.
  - Explicit exceptions include `ValueError`.
- [66–230](../../tools/prepare.py#L66) `main()`
  - Pins runtime and suite file inventories, writes the profile and verifies any approved-plan binding.
  - Calls include `argparse.ArgumentParser`, `parser.add_subparsers`, `sub.add_parser`, `p.add_argument`, `parser.parse_args`, `args.workspace.resolve`, `args.runtime.resolve`, `shutil.which`, `roots.append`.

<a id="tools-prepare-winfall-coverage-revision-py"></a>
