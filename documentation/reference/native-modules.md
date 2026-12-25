# Native QA modules

Source-linked interface inventory. Signatures and call names are taken from the inspected working tree. Calls are static references and may include conditional paths. See [architecture](../architecture.md) for flow and [contracts](contracts.md) for authority and data boundaries.

<a id="supervisor-native-qa-init-py"></a>
## [supervisor/native_qa/__init__.py](../../supervisor/native_qa/__init__.py)

Supervisor-owned native testing infrastructure.


<a id="supervisor-native-qa-atspi-py"></a>
## [supervisor/native_qa/atspi.py](../../supervisor/native_qa/atspi.py)

Executes Linux accessibility actions using the guest desktop accessibility interface.

Source description: Restricted AT-SPI operations in the Linux guest's desktop session.

- [9–58](../../supervisor/native_qa/atspi.py#L9) `main(request)`
  - Calls include `pyatspi.Registry.getDesktop`, `gi.require_version`, `Gdk.get_default_root_window`, `Gdk.pixbuf_get_from_window`, `pix.save_to_bufferv`, `pending.pop`, `pending.extend`, `window.get_width`, `window.get_height`.
  - Explicit exceptions include `ValueError`.

<a id="supervisor-native-qa-browser-runner-py"></a>
## [supervisor/native_qa/browser_runner.py](../../supervisor/native_qa/browser_runner.py)

Serves bounded browser actions using Playwright inside the browser environment.

Source description: Trusted browser container entry point. No arbitrary scripts or URLs.

- [13–154](../../supervisor/native_qa/browser_runner.py#L13) `serve()`
  - Calls include `pw.chromium.launch`, `os.environ.get`, `browser.new_context`, `context.route`, `context.new_page`, `page.set_default_timeout`, `page.on`, `selector.startswith`, `page.locator`.
  - Explicit exceptions include `ValueError`.
- [157–158](../../supervisor/native_qa/browser_runner.py#L157) `runner_port()`
  - Calls include `os.environ.get`.

<a id="supervisor-native-qa-build-py"></a>
## [supervisor/native_qa/build.py](../../supervisor/native_qa/build.py)

Resolves candidate build recipes and caches build receipts; static builds package inventoried assets without candidate execution.

Source description: Coordinator-owned isolated candidate builds. Recipes are operator configuration.

- [18–22](../../supervisor/native_qa/build.py#L18) `relative(name)`
  - Calls include `ValueError`, `PurePosixPath`.
  - Explicit exceptions include `ValueError`.
- [25–30](../../supervisor/native_qa/build.py#L25) `sha(path)`
  - Calls include `hashlib.sha256`, `h.hexdigest`, `path.open`, `h.update`, `stream.read`, `iter`.
- [33–37](../../supervisor/native_qa/build.py#L33) `docker(args, timeout=120)`
  - Calls include `subprocess.run`, `p.stdout.strip`, `RuntimeError`, `map`.
  - Explicit exceptions include `RuntimeError`.
- [40–52](../../supervisor/native_qa/build.py#L40) `copy_executable(artifact, container, temporary)`
  - Calls include `tarfile.open`, `tarfile.TarInfo`, `archive.open`, `subprocess.run`, `artifact.stat`, `artifact.open`, `tar.addfile`, `RuntimeError`.
  - Explicit exceptions include `RuntimeError`.
- [55–58](../../supervisor/native_qa/build.py#L55) `check_image(image)`
  - Calls include `json.loads`, `docker`, `ValueError`.
  - Explicit exceptions include `ValueError`.
- [61–319](../../supervisor/native_qa/build.py#L61) **Builds**
  - [62–63](../../supervisor/native_qa/build.py#L62) `__init__(self, root)`
    - Calls include `Path`.
  - [65–82](../../supervisor/native_qa/build.py#L65) `resolve(self, candidate, recipe, source=None, files=None, stop=lambda: False)`
  - Locks the candidate/recipe build key and resolves or creates its verified artifact receipt.
    - Calls include `c.candidate_identity`, `c.digest`, `time.monotonic`, `lock.close`, `time.sleep`, `self.root.mkdir`, `self._resolve`, `try_lock`, `stop`.
    - Explicit exceptions include `RuntimeError`.
  - [84–248](../../supervisor/native_qa/build.py#L84) `_resolve(self, key, candidate, recipe, source, files, stop)`
    - Calls include `receipt.is_file`, `recipe.get`, `time.monotonic`, `json.loads`, `tempfile.TemporaryDirectory`, `tree.mkdir`, `files.items`, `receipt.read_text`, `IMAGE.fullmatch`.
    - Explicit exceptions include `RuntimeError`, `ValueError`.
  - [250–306](../../supervisor/native_qa/build.py#L250) `static_build(self, key, candidate, recipe, source, files, stop)`
    - Package inventoried static assets without executing candidate code.
    - Calls include `time.monotonic`, `json.loads`, `tempfile.TemporaryDirectory`, `folder.mkdir`, `shutil.copyfile`, `pending.write_text`, `pending.replace`, `package.is_symlink`, `package.read_text`.
    - Explicit exceptions include `ValueError`.
  - [309–319](../../supervisor/native_qa/build.py#L309) `config(data, folder)`
    - Calls include `deploy.get`.

<a id="supervisor-native-qa-contracts-py"></a>
## [supervisor/native_qa/contracts.py](../../supervisor/native_qa/contracts.py)

Validates native action, identity, digest and observation formats before providers consume them.

Source description: Restricted native QA data contracts. Requests never contain commands.

- [19–21](../../supervisor/native_qa/contracts.py#L19) `digest(value)`
  - Calls include `hashlib.sha256`, `json.dumps`.
- [24–25](../../supervisor/native_qa/contracts.py#L24) `path_matches(path, pattern)`
  - Calls include `fnmatch.fnmatchcase`, `pattern.endswith`, `path.startswith`.
- [28–31](../../supervisor/native_qa/contracts.py#L28) `identifier(value)`
  - Calls include `IDENTIFIER.fullmatch`, `ValueError`.
  - Explicit exceptions include `ValueError`.
- [34–37](../../supervisor/native_qa/contracts.py#L34) `sha(value)`
  - Calls include `SHA.fullmatch`, `ValueError`.
  - Explicit exceptions include `ValueError`.
- [40–46](../../supervisor/native_qa/contracts.py#L40) `candidate_identity(value)`
  - Calls include `sha`, `identifier`, `ValueError`.
  - Explicit exceptions include `ValueError`.
- [49–84](../../supervisor/native_qa/contracts.py#L49) `action(platform, value)`
  - Validate bounded data before an adapter sees it.
  - Calls include `value.get`, `ValueError`, `identifier`.
  - Explicit exceptions include `ValueError`.
- [87–93](../../supervisor/native_qa/contracts.py#L87) `plan(platform, value)`
  - Calls include `ValueError`, `action`.
  - Explicit exceptions include `ValueError`.
- [96–121](../../supervisor/native_qa/contracts.py#L96) `observed_results(actions, results, failed=False)`
  - Verify action order and recompute native assertions from observed state.
  - Calls include `result.get`.
- [124–139](../../supervisor/native_qa/contracts.py#L124) `diagnostic_catalog(check)`
  - Validate optional reviewed vocabulary for temporary behavioral journeys.
  - Calls include `check.get`, `assertions.items`, `ValueError`, `action`.
  - Explicit exceptions include `ValueError`.

<a id="supervisor-native-qa-desktop-node-py"></a>
## [supervisor/native_qa/desktop_node.py](../../supervisor/native_qa/desktop_node.py)

Runs desktop application actions and lifecycle operations on an enrolled native node.

Source description: Desktop automation inside a disposable guest only.

- [15–86](../../supervisor/native_qa/desktop_node.py#L15) **Desktop**
  - [16–18](../../supervisor/native_qa/desktop_node.py#L16) `__init__(self, config, platform)`
  - [20–23](../../supervisor/native_qa/desktop_node.py#L20) `save(self, directory, state)`
    - Calls include `tmp.write_text`, `tmp.replace`, `json.dumps`.
  - [25–39](../../supervisor/native_qa/desktop_node.py#L25) `create(self, directory, state, template, app)`
    - Calls include `install.mkdir`, `shutil.copyfile`, `target.chmod`, `x.replace`, `run`, `ValueError`.
    - Explicit exceptions include `ValueError`.
  - [41–69](../../supervisor/native_qa/desktop_node.py#L41) `execute(self, directory, state, item, apps)`
    - Calls include `c.action`, `subprocess.run`, `json.loads`, `executable.is_relative_to`, `subprocess.Popen`, `path.exists`, `proc.poll`, `json.dumps`, `path.read_text`.
    - Explicit exceptions include `RuntimeError`, `ValueError`.
  - [71–74](../../supervisor/native_qa/desktop_node.py#L71) `ready(self, directory, state, apps)`
    - Calls include `executable.is_relative_to`, `executable.is_file`.
  - [76–86](../../supervisor/native_qa/desktop_node.py#L76) `destroy(self, directory, state)`
    - Calls include `proc.terminate`, `proc.poll`, `proc.wait`, `state.get`, `proc.kill`, `self.processes.pop`, `RuntimeError`.
    - Explicit exceptions include `RuntimeError`.

<a id="supervisor-native-qa-enrollment-py"></a>
## [supervisor/native_qa/enrollment.py](../../supervisor/native_qa/enrollment.py)

Validates app identities, creates enrollment certificates and prepares Android fixture and node setup.

Source description: Managed native node enrollment and known-good Android fixture preparation.

- [18–36](../../supervisor/native_qa/enrollment.py#L18) `validate_app(platform, app)`
  - Calls include `app.items`, `ValueError`, `relative`.
  - Explicit exceptions include `ValueError`.
- [39–42](../../supervisor/native_qa/enrollment.py#L39) `save(path, value)`
  - Calls include `path.with_suffix`, `temporary.write_text`, `temporary.replace`, `json.dumps`.
- [45–54](../../supervisor/native_qa/enrollment.py#L45) `openssl()`
  - Calls include `shutil.which`, `candidate.is_file`, `ValueError`, `host`, `Path`.
  - Explicit exceptions include `ValueError`.
- [57–64](../../supervisor/native_qa/enrollment.py#L57) `private_directory(path)`
  - Calls include `path.mkdir`, `path.chmod`, `csv.reader`, `host`, `run`, `next`.
- [67–99](../../supervisor/native_qa/enrollment.py#L67) `certificates(directory, name='localhost')`
  - Create once inside an operator-only directory. Never overwrite enrollment keys.
  - Calls include `re.fullmatch`, `tempfile.TemporaryDirectory`, `directory.rmdir`, `stage.replace`, `ext.write_text`, `private_directory`, `ValueError`, `run`, `openssl`.
  - Explicit exceptions include `ValueError`.
- [102–104](../../supervisor/native_qa/enrollment.py#L102) `fingerprint(cert)`
  - Calls include `hashlib.sha256`, `ssl.PEM_cert_to_DER_cert`, `Path`.
- [107–163](../../supervisor/native_qa/enrollment.py#L107) `android_fixture(root, sdk, jdk)`
  - Build a tiny signed native app with an observable Cancel button.
  - Calls include `root.mkdir`, `c.digest`, `artifact.exists`, `receipt.exists`, `json.loads`, `tempfile.TemporaryDirectory`, `receipt.read_text`, `path.is_file`, `zipfile.ZipFile`.
  - Explicit exceptions include `ValueError`.
- [166–222](../../supervisor/native_qa/enrollment.py#L166) `android_node(root, sdk_info, jdk)`
  - Calls include `path.exists`, `avd.is_dir`, `json.loads`, `existing.get`, `node.request`, `path.read_text`, `stop.unlink`, `hashlib.sha256`, `subprocess.Popen`.
  - Explicit exceptions include `ValueError`.
- [225–244](../../supervisor/native_qa/enrollment.py#L225) `android_startup(root, remove=False)`
  - Start the owned node at the operator's next login.
  - Calls include `c.digest`, `subprocess.run`, `path.unlink`, `path.parent.mkdir`, `path.write_text`, `Path.home`, `subprocess.list2cmdline`, `v.replace`, `host`.
- [247–261](../../supervisor/native_qa/enrollment.py#L247) `stop_android(root)`
  - Calls include `stop.touch`, `directory.exists`, `leases.exists`, `time.monotonic`, `time.sleep`, `p.is_dir`, `stop.with_suffix`, `leases.iterdir`, `android_startup`.
  - Explicit exceptions include `ValueError`.

<a id="supervisor-native-qa-guest-build-py"></a>
## [supervisor/native_qa/guest_build.py](../../supervisor/native_qa/guest_build.py)

Executes reviewed build recipes inside a disposable guest and verifies transferred build outputs.

Source description: Build only inside a disposable desktop guest under a restricted account.

- [19–152](../../supervisor/native_qa/guest_build.py#L19) `build(config, request)`
  - Calls include `c.candidate_identity`, `base64.b64decode`, `c.identifier`, `c.digest`, `socket.create_connection`, `tempfile.TemporaryDirectory`, `work.mkdir`, `config.get`, `tmp.chmod`.
  - Explicit exceptions include `RuntimeError`, `ValueError`.

<a id="supervisor-native-qa-guest-jobs-py"></a>
## [supervisor/native_qa/guest_jobs.py](../../supervisor/native_qa/guest_jobs.py)

Validates bounded guest jobs and recomputes verdicts from authenticated runner observations.

Source description: Candidate-bound guest test definitions and coordinator-side observations.

- [6–47](../../supervisor/native_qa/guest_jobs.py#L6) `validate(job)`
  - Checks bounded files, argv, execution mode, timeout and concrete observation fields.
  - Calls include `job.get`, `names.add`, `name.casefold`, `name.split`, `ValueError`, `relative`, `PurePosixPath`.
  - Explicit exceptions include `ValueError`.
- [50–55](../../supervisor/native_qa/guest_jobs.py#L50) `plan(platform, value)`
  - Calls include `c.plan`, `validate`, `ValueError`.
  - Explicit exceptions include `ValueError`.
- [58–81](../../supervisor/native_qa/guest_jobs.py#L58) `measured(job, receipt)`
  - Recomputes the verdict from the authenticated observer or probe receipt.
  - Recompute the verdict from authenticated runner observations.
  - Calls include `job.get`, `receipt.get`, `c.digest`, `probe.get`, `validate`.
- [84–111](../../supervisor/native_qa/guest_jobs.py#L84) `source_bundle(source, files)`
  - Transfer only the coordinator's verified candidate inventory.
  - Calls include `io.BytesIO`, `buffer.getvalue`, `zipfile.ZipFile`, `files.items`, `path.read_bytes`, `archive.writestr`, `path.is_symlink`, `base64.b64encode`, `hashlib.sha256`.
  - Explicit exceptions include `ValueError`.

<a id="supervisor-native-qa-guest-test-py"></a>
## [supervisor/native_qa/guest_test.py](../../supervisor/native_qa/guest_test.py)

Executes reviewed observer jobs in an owned desktop guest and returns bound receipts.

Source description: Execute reviewed test jobs inside an owned disposable desktop guest.

- [18–270](../../supervisor/native_qa/guest_test.py#L18) `run(config, request, directory, state)`
  - Calls include `guest_jobs.validate`, `c.digest`, `socket.create_connection`, `tempfile.TemporaryDirectory`, `work.mkdir`, `evidence_root.mkdir`, `request.get`, `job.get`, `config.get`.
  - Explicit exceptions include `RuntimeError`, `ValueError`.

<a id="supervisor-native-qa-integration-py"></a>
## [supervisor/native_qa/integration.py](../../supervisor/native_qa/integration.py)

Connects approved native checks to builds, providers, diagnostics, finding admission and release verification.

Source description: Optional native QA scheduling and read-only release verification.

- [16–17](../../supervisor/native_qa/integration.py#L16) `check_plan(check)`
  - Calls include `check.get`.
- [20–27](../../supervisor/native_qa/integration.py#L20) `gate_identity(p)`
  - Calls include `c.digest`, `hashlib.sha256`, `Path`.
- [30–58](../../supervisor/native_qa/integration.py#L30) `policy(cfg)`
  - Calls include `cfg.get`, `c.identifier`, `seen.add`, `guest_jobs.plan`, `c.diagnostic_catalog`, `p.get`, `check.get`, `ValueError`, `fixture_contract`.
  - Explicit exceptions include `ValueError`.
- [61–83](../../supervisor/native_qa/integration.py#L61) `manager(root, p, readonly=False)`
  - Calls include `p.get`, `c.digest`, `Manager`, `Path`, `capabilities`, `host`, `LocalWeb`, `Compose`, `Node`.
- [86–93](../../supervisor/native_qa/integration.py#L86) `capabilities(p)`
  - Calls include `json.loads`, `path.read_text`, `data.get`, `Path`.
- [96–115](../../supervisor/native_qa/integration.py#L96) `check_capability(p, check)`
  - Calls include `c.digest`, `registered.get`, `p.get`, `capabilities`, `validate_runtime`, `ValueError`.
  - Explicit exceptions include `ValueError`.
- [118–120](../../supervisor/native_qa/integration.py#L118) `environment(p, check, candidate, root, source=None, files=None, stop=lambda: False)`
  - Calls include `check_capability`, `Builds`.
- [123–124](../../supervisor/native_qa/integration.py#L123) `test_identity(p, check)`
  - Calls include `c.digest`, `gate_identity`.
- [127–141](../../supervisor/native_qa/integration.py#L127) `fixture_contract(check)`
  - Reviewed mutable fixture and reset requirements.
  - Calls include `check.get`, `p.startswith`, `p.split`, `ValueError`.
  - Explicit exceptions include `ValueError`.
- [144–147](../../supervisor/native_qa/integration.py#L144) `applicable_checks(p, definitions=None)`
  - A mixed journey is usable only when all its requirements are applicable.
- [150–166](../../supervisor/native_qa/integration.py#L150) `diagnostic_catalog(p, allowed)`
  - Calls include `p.get`, `entry.get`, `x.get`, `allowed.items`, `capabilities`, `ready`, `applicable_checks`.
- [169–224](../../supervisor/native_qa/integration.py#L169) `diagnostic_plan(p, request, allowed)`
  - Compile a bounded journey from the reviewed action and observation catalog.
  - Calls include `guest_jobs.plan`, `check.get`, `actions.append`, `c.plan`, `c.action`, `request.get`, `c.digest`, `a.get`, `next`.
  - Explicit exceptions include `ValueError`.
- [227–244](../../supervisor/native_qa/integration.py#L227) `diagnose(cfg, root, candidate, requests, allowed, source, files, stop)`
  - Calls include `c.digest`, `row.update`, `row.get`, `rows.append`, `json.loads`, `p.get`, `policy`, `ValueError`, `diagnostic_plan`.
  - Explicit exceptions include `ValueError`.
- [247–261](../../supervisor/native_qa/integration.py#L247) `diagnostic_replay(cfg, root, candidate, request, allowed, source=None, files=None, stop=lambda: False, purpose='corroboration', expected_config=None)`
  - Execute the exact reviewed diagnostic sequence through the normal runner.
  - Calls include `c.digest`, `row.get`, `policy`, `diagnostic_plan`, `run_review`, `RuntimeError`, `test_identity`, `manager`.
  - Explicit exceptions include `RuntimeError`.
- [264–323](../../supervisor/native_qa/integration.py#L264) `diagnostic_findings(cfg, root, candidate, diagnostics, proposals, definitions, path, a, source, files, stop)`
  - Corroborate only the requested original sequence, then admit through normal triage.
  - Calls include `proposal.get`, `a.write_json`, `m.evidence_config`, `json.loads`, `records.append`, `record.update`, `name.startswith`, `cfg.get`, `m.matches`.
- [326–339](../../supervisor/native_qa/integration.py#L326) `validate_diagnostic_record(cfg, root, candidate, record, definitions)`
  - Calls include `c.digest`, `m.matches`, `policy`, `diagnostic_plan`, `environment`, `manager`, `ValueError`, `test_identity`.
  - Explicit exceptions include `ValueError`.
- [342–358](../../supervisor/native_qa/integration.py#L342) `matches_failure(cfg, root, candidate, check_id, evidence, config=None)`
  - Calls include `m.matches`, `json.loads`, `policy`, `next`, `manager`, `environment`, `__import__`, `test_identity`, `check_plan`.
- [361–490](../../supervisor/native_qa/integration.py#L361) `run_review(cfg, root, candidate, changed=None, stop=lambda: False, final=False, only=None, impact=None, source=None, files=None, definitions=None, purpose='verification', expected_config=None, diagnostic=None, check_override=None)`
  - Selects applicable approved native checks and records candidate-bound provider results.
  - Calls include `m.recover`, `row.get`, `results.append`, `m.begin_attempt`, `time.monotonic`, `m.bind_attempt`, `m.execute`, `m.finish_attempt`, `m.describe`.
  - Explicit exceptions include `ValueError`.
- [493–531](../../supervisor/native_qa/integration.py#L493) `corroborate(cfg, root, candidate, rows, proposals, source, files, stop)`
  - Replays approved failed checks identified by independent QA for finding admission.
  - Replay only approved failed checks explicitly identified by independent QA.
  - Calls include `proposal.get`, `m.evidence_config`, `prior.get`, `check.get`, `reproduction.startswith`, `row.get`, `m.matches`, `c.path_matches`, `policy`.
- [534–571](../../supervisor/native_qa/integration.py#L534) `findings(cfg, root, candidate, rows, files, definitions, path, a, proposed=())`
  - Only operator-scoped, twice-observed assertion failures may enter triage.
  - Calls include `records.append`, `a.write_json`, `proposals.append`, `record.update`, `f.get`, `check.get`, `row.get`, `a.sha_file`, `raw.get`.
- [574–599](../../supervisor/native_qa/integration.py#L574) `release_ready(cfg, root, candidate, rows, definitions=None)`
  - Verifies required native proof against the current candidate without acquiring a new environment.
  - Calls include `by_id.get`, `p.get`, `row.get`, `m.verify`, `policy`, `manager`, `applicable_checks`, `environment`, `__import__`.

<a id="supervisor-native-qa-local-web-py"></a>
## [supervisor/native_qa/local_web.py](../../supervisor/native_qa/local_web.py)

Runs static web browser workers against isolated inventoried assets and manages local leases.

Source description: Isolated static asset serving and bounded local Chromium interaction.

- [26–31](../../supervisor/native_qa/local_web.py#L26) `file_digest(path)`
  - Calls include `hashlib.sha256`, `h.hexdigest`, `h.update`, `stream.read`, `iter`, `Path`.
- [34–37](../../supervisor/native_qa/local_web.py#L34) `runtime_identity(python, browser)`
  - Calls include `file_digest`, `Path`.
- [40–42](../../supervisor/native_qa/local_web.py#L40) `validate_runtime(runtime)`
  - Calls include `runtime_identity`, `ValueError`.
  - Explicit exceptions include `ValueError`.
- [45–79](../../supervisor/native_qa/local_web.py#L45) `worker(artifact, directory)`
  - Calls include `time.monotonic`, `os.environ.update`, `zipfile.ZipFile`, `runpy.run_path`, `server.shutdown`, `server.server_close`, `archive.read`, `threading.Thread`, `archive.namelist`.
- [82–174](../../supervisor/native_qa/local_web.py#L82) **LocalWeb**
  - [85–88](../../supervisor/native_qa/local_web.py#L85) `__init__(self, root)`
    - Calls include `self.root.mkdir`, `Path`.
  - [90–91](../../supervisor/native_qa/local_web.py#L90) `directory(self, lease)`
    - Calls include `c.identifier`.
  - [93–100](../../supervisor/native_qa/local_web.py#L93) `request(self, directory, endpoint, payload)`
    - Calls include `json.loads`, `json.load`, `json.dumps`, `Request`, `urlopen`.
  - [102–130](../../supervisor/native_qa/local_web.py#L102) `create(self, lease)`
    - Calls include `json.loads`, `directory.mkdir`, `secrets.token_hex`, `env.update`, `subprocess.Popen`, `c.sha`, `json.dumps`, `time.sleep`, `time.time`.
    - Explicit exceptions include `RuntimeError`, `ValueError`.
  - [132–133](../../supervisor/native_qa/local_web.py#L132) `execute(self, lease, action)`
    - Calls include `c.action`, `self.request`, `self.directory`.
  - [135–142](../../supervisor/native_qa/local_web.py#L135) `ready(self, lease)`
    - Calls include `json.loads`, `self.directory`, `Request`, `urlopen`.
  - [144–145](../../supervisor/native_qa/local_web.py#L144) `capture(self, lease, action)`
    - Calls include `self.request`, `self.directory`.
  - [147–149](../../supervisor/native_qa/local_web.py#L147) `reset(self, lease)`
    - Calls include `RuntimeError`, `self.request`, `self.directory`.
    - Explicit exceptions include `RuntimeError`.
  - [151–174](../../supervisor/native_qa/local_web.py#L151) `destroy(self, lease)`
    - Calls include `shutil.rmtree`, `directory.exists`, `process.wait`, `time.monotonic`, `time.sleep`, `process.kill`, `process.poll`, `self.directory`, `self.processes.pop`.
    - Explicit exceptions include `RuntimeError`.

<a id="supervisor-native-qa-locking-py"></a>
## [supervisor/native_qa/locking.py](../../supervisor/native_qa/locking.py)

Provides OS-level nonblocking locks for native lease ownership.

Source description: Nonblocking process ownership locks for coordinator-managed files.

- [5–18](../../supervisor/native_qa/locking.py#L5) `try_lock(path)`
  - Calls include `path.open`, `stream.seek`, `msvcrt.locking`, `fcntl.flock`, `stream.close`, `stream.fileno`.

<a id="supervisor-native-qa-mac-build-py"></a>
## [supervisor/native_qa/mac_build.py](../../supervisor/native_qa/mac_build.py)

Builds candidate source on an authorized Apple host and packages the resulting application.

Source description: Optional Xcode builder on an enrolled Mac with an operator-pinned sandbox profile.

- [18–24](../../supervisor/native_qa/mac_build.py#L18) `archive_source(tree, destination)`
  - Calls include `zipfile.ZipFile`, `tree.rglob`, `path.is_file`, `destination.stat`, `archive.write`, `path.relative_to`, `ValueError`.
  - Explicit exceptions include `ValueError`.
- [27–111](../../supervisor/native_qa/mac_build.py#L27) `build(config, request)`
  - Calls include `c.identifier`, `c.candidate_identity`, `base64.b64decode`, `c.digest`, `c.sha`, `tempfile.TemporaryDirectory`, `source.mkdir`, `home.mkdir`, `profile.read_text`.
  - Explicit exceptions include `ValueError`.

<a id="supervisor-native-qa-manager-py"></a>
## [supervisor/native_qa/manager.py](../../supervisor/native_qa/manager.py)

Persists native attempts and leases, enforces limits, executes provider actions and verifies latest matching receipts.

Source description: Durable, Supervisor-owned leases and evidence. State must be operator-owned.

- [16–599](../../supervisor/native_qa/manager.py#L16) **Manager**
  - [17–57](../../supervisor/native_qa/manager.py#L17) `__init__(self, root, providers, max_active=2, max_memory_mb=8192, readonly=False)`
    - Calls include `db.executescript`, `self.root.mkdir`, `ValueError`, `self.db`, `Path`.
    - Explicit exceptions include `ValueError`.
  - [59–79](../../supervisor/native_qa/manager.py#L59) `begin_attempt(self, project, platform, candidate, test_id, actions, config=None, purpose='verification')`
    - Record an attempt before resolving the build or acquiring a runtime.
    - Calls include `uuid.uuid4`, `db.execute`, `json.dumps`, `c.digest`, `time.time`, `guest_jobs.plan`, `ValueError`, `self.lock`, `self.db`.
    - Explicit exceptions include `ValueError`.
  - [81–83](../../supervisor/native_qa/manager.py#L81) `bind_attempt(self, attempt, config)`
    - Calls include `db.execute`, `c.digest`, `self.db`.
  - [85–87](../../supervisor/native_qa/manager.py#L85) `attempt_error(self, attempt, error)`
    - Calls include `db.execute`, `self.db`.
  - [89–96](../../supervisor/native_qa/manager.py#L89) `finish_attempt(self, attempt, evidence=None)`
    - Calls include `db.execute`, `time.time`, `self.unlock`, `self.db`.
  - [98–107](../../supervisor/native_qa/manager.py#L98) `reuse_attempt(self, attempt)`
    - Discard the preflight reservation when an existing result is reused.
    - Calls include `db.execute`, `self.unlock`, `self.db`.
  - [110–122](../../supervisor/native_qa/manager.py#L110) `db(self)`
    - Calls include `sqlite3.connect`, `db.commit`, `db.close`, `db.rollback`, `path.as_uri`.
  - [124–130](../../supervisor/native_qa/manager.py#L124) `lease(self, lease_id)`
    - Calls include `c.identifier`, `db.execute`, `self.db`, `ValueError`.
    - Explicit exceptions include `ValueError`.
  - [132–142](../../supervisor/native_qa/manager.py#L132) `lock(self, lease_id)`
    - An OS-held lock survives concurrent coordinators and releases on process exit.
    - Calls include `directory.mkdir`, `c.identifier`, `try_lock`.
  - [144–147](../../supervisor/native_qa/manager.py#L144) `unlock(self, lease_id)`
    - Calls include `stream.close`, `self._locks.pop`.
  - [149–196](../../supervisor/native_qa/manager.py#L149) `acquire(self, project, platform, candidate, config, memory_mb=2048, ttl=600)`
  - Reserves a resource-limited lease before creating the provider environment and checking readiness.
    - Calls include `c.identifier`, `c.candidate_identity`, `time.monotonic`, `uuid.uuid4`, `db.execute`, `provider.ready`, `json.dumps`, `readiness.get`, `provider.capture`.
    - Explicit exceptions include `RuntimeError`, `ValueError`.
  - [198–203](../../supervisor/native_qa/manager.py#L198) `transition(self, lease_id, old, new)`
    - Calls include `db.execute`, `self.db`, `ValueError`.
    - Explicit exceptions include `ValueError`.
  - [205–208](../../supervisor/native_qa/manager.py#L205) `cancel(self, lease_id)`
    - Calls include `db.execute`, `self.lease`, `self.db`.
  - [210–217](../../supervisor/native_qa/manager.py#L210) `timing(self, lease_id, **values)`
    - Calls include `db.execute`, `data.update`, `json.loads`, `json.dumps`, `self.db`.
  - [219–232](../../supervisor/native_qa/manager.py#L219) `execute(self, lease_id, test_id, actions, keep=False, stop=lambda: False, attempt=None, purpose='verification', fixture=None, source=None, files=None)`
  - Records an attempt and runs approved actions or a guest job within the lease.
    - Calls include `json.loads`, `self.lease`, `self.begin_attempt`, `self._execute`, `self.finish_attempt`.
  - [234–250](../../supervisor/native_qa/manager.py#L234) `reset(self, lease_id)`
    - Restore the mutable state of a compatible lease and attest the reset.
    - Calls include `time.monotonic`, `provider.reset`, `provider.ready`, `result.get`, `health.get`, `self.lease`, `self.timing`, `RuntimeError`, `hasattr`.
    - Explicit exceptions include `RuntimeError`.
  - [252–394](../../supervisor/native_qa/manager.py#L252) `_execute(self, lease_id, test_id, actions, keep, stop, attempt, fixture, source, files)`
    - Calls include `c.identifier`, `guest_jobs.plan`, `time.time`, `path.write_text`, `json.loads`, `c.digest`, `uuid.uuid4`, `json.dumps`, `db.execute`.
    - Explicit exceptions include `ValueError`.
  - [396–400](../../supervisor/native_qa/manager.py#L396) `verify(self, evidence_id, *, project, platform, candidate, config, test_id, actions)`
    - Calls include `self.matches`, `self.current`.
  - [402–408](../../supervisor/native_qa/manager.py#L402) `evidence_config(self, evidence_id)`
    - Read the originating runtime binding for a recorded observation.
    - Calls include `c.identifier`, `json.loads`, `db.execute`, `self.db`.
  - [410–420](../../supervisor/native_qa/manager.py#L410) `latest_attempt(self, *, project, platform, candidate, config, test_id, actions, exclude=None)`
    - Select the current exact-input attempt, including unfinished or failed preflight.
    - Calls include `db.execute`, `json.dumps`, `c.digest`, `guest_jobs.plan`, `self.db`.
  - [422–424](../../supervisor/native_qa/manager.py#L422) `current(self, evidence_id, **binding)`
    - Calls include `self.latest_attempt`.
  - [426–431](../../supervisor/native_qa/manager.py#L426) `find_verified(self, exclude=None, **binding)`
    - Calls include `self.latest_attempt`, `self.matches`.
  - [433–438](../../supervisor/native_qa/manager.py#L433) `has_candidate_test(self, project, platform, candidate, test_id, actions)`
    - Calls include `db.execute`, `json.dumps`, `c.digest`, `guest_jobs.plan`, `self.db`.
  - [440–465](../../supervisor/native_qa/manager.py#L440) `describe(self, evidence_id)`
    - Calls include `c.identifier`, `json.loads`, `data.get`, `db.execute`, `hashlib.sha256`, `r.get`, `self.db`, `ValueError`.
    - Explicit exceptions include `ValueError`.
  - [467–523](../../supervisor/native_qa/manager.py#L467) `matches(self, evidence_id, *, project, platform, candidate, config, test_id, actions, failed)`
  - Checks the receipt against candidate, configuration, test identity and latest attempt ordering.
    - Calls include `json.loads`, `c.IDENTIFIER.fullmatch`, `data.get`, `result.get`, `db.execute`, `source.get`, `c.digest`, `c.observed_results`, `hashlib.sha256`.
  - [526–532](../../supervisor/native_qa/manager.py#L526) `guest_observed(job, data, failed)`
    - Calls include `receipt.get`, `guest_jobs.measured`.
  - [534–548](../../supervisor/native_qa/manager.py#L534) `cleanup(self, lease_id)`
    - Calls include `time.monotonic`, `self.lease`, `self.transition`, `self.timing`, `self.unlock`, `round`.
  - [550–552](../../supervisor/native_qa/manager.py#L550) `close(self, lease_id)`
    - Calls include `self.transition`, `self.cleanup`.
  - [555–560](../../supervisor/native_qa/manager.py#L555) `finish_abandoned(db, owner)`
    - Calls include `db.execute`, `time.time`.
  - [562–591](../../supervisor/native_qa/manager.py#L562) `recover(self)`
  - Reconciles abandoned leases whose ownership locks can be acquired.
    - Calls include `db.execute`, `errors.append`, `self.db`, `self.lock`, `self.lease`, `self.cleanup`, `self.unlock`, `self.transition`, `self.finish_abandoned`.
  - [593–599](../../supervisor/native_qa/manager.py#L593) `status(self)`
    - Calls include `db.execute`, `self.db`.

<a id="supervisor-native-qa-mobile-node-py"></a>
## [supervisor/native_qa/mobile_node.py](../../supervisor/native_qa/mobile_node.py)

Implements Android emulator and iOS simulator lifecycle and actions through ADB or simulator tooling.

Source description: Trusted Android and iOS device operations for a dedicated testing node.

- [16–25](../../supervisor/native_qa/mobile_node.py#L16) `webdriver(path, data=None, method=None)`
  - Calls include `json.load`, `value.get`, `json.dumps`, `Request`, `urlopen`, `RuntimeError`.
  - Explicit exceptions include `RuntimeError`.
- [28–217](../../supervisor/native_qa/mobile_node.py#L28) **Mobile**
  - [29–32](../../supervisor/native_qa/mobile_node.py#L29) `__init__(self, config, platform)`
    - Calls include `config.get`, `Path`.
  - [34–36](../../supervisor/native_qa/mobile_node.py#L34) `adb(self, state, *args, timeout=60)`
    - Calls include `run`.
  - [38–39](../../supervisor/native_qa/mobile_node.py#L38) `sim(self, *args, timeout=120)`
    - Calls include `run`.
  - [41–106](../../supervisor/native_qa/mobile_node.py#L41) `create(self, directory, state, template, app)`
    - Calls include `shutil.copytree`, `caps.update`, `template.get`, `subprocess.Popen`, `time.time`, `time.sleep`, `p.is_symlink`, `process.poll`, `source.rglob`.
    - Explicit exceptions include `RuntimeError`, `ValueError`.
  - [109–112](../../supervisor/native_qa/mobile_node.py#L109) `save(directory, state)`
    - Calls include `tmp.write_text`, `tmp.replace`, `json.dumps`.
  - [114–158](../../supervisor/native_qa/mobile_node.py#L114) `execute(self, directory, state, item, apps)`
    - Calls include `c.action`, `element.values`, `webdriver`, `ValueError`, `self.adb`, `self.sim`, `next`, `iter`.
    - Explicit exceptions include `ValueError`.
  - [160–170](../../supervisor/native_qa/mobile_node.py#L160) `ready(self, directory, state, apps)`
    - Calls include `webdriver`, `self.adb`, `self.sim`.
  - [172–185](../../supervisor/native_qa/mobile_node.py#L172) `reset(self, directory, state, apps)`
    - Reset app data only. Device settings and keychain require a fresh lease.
    - Calls include `self.ready`, `self.adb`, `self.sim`, `RuntimeError`, `ValueError`.
    - Explicit exceptions include `RuntimeError`, `ValueError`.
  - [187–217](../../supervisor/native_qa/mobile_node.py#L187) `destroy(self, directory, state)`
    - Calls include `state.get`, `errors.append`, `process.poll`, `process.terminate`, `process.wait`, `process.kill`, `self.sim`, `self.processes.pop`, `webdriver`.
    - Explicit exceptions include `RuntimeError`, `ValueError`.

<a id="supervisor-native-qa-node-server-py"></a>
## [supervisor/native_qa/node_server.py](../../supervisor/native_qa/node_server.py)

Exposes authenticated native node operations and recovers owned leases.

Source description: Dedicated native node service. Requires client certificates and an explicit allowlist.

- [16–164](../../supervisor/native_qa/node_server.py#L16) **Service**
  - [17–32](../../supervisor/native_qa/node_server.py#L17) `__init__(self, config)`
    - Calls include `config.get`, `self.root.mkdir`, `ValueError`, `Desktop`, `Mobile`, `Path`.
    - Explicit exceptions include `ValueError`.
  - [34–38](../../supervisor/native_qa/node_server.py#L34) `directory(self, lease)`
    - Calls include `c.identifier`, `ValueError`.
    - Explicit exceptions include `ValueError`.
  - [40–42](../../supervisor/native_qa/node_server.py#L40) `load(self, lease)`
    - Calls include `json.loads`, `path.read_text`, `self.directory`.
  - [44–51](../../supervisor/native_qa/node_server.py#L44) `destroy(self, lease)`
    - Calls include `shutil.rmtree`, `directory.exists`, `self.directory`, `self.load`, `self.backend.destroy`.
  - [53–64](../../supervisor/native_qa/node_server.py#L53) `recover(self)`
    - Calls include `directory.is_symlink`, `directory.is_dir`, `time.time`, `errors.append`, `self.root.iterdir`, `self.load`, `self.destroy`.
  - [66–122](../../supervisor/native_qa/node_server.py#L66) `create(self, r)`
    - Calls include `directory.exists`, `c.identifier`, `c.candidate_identity`, `base64.b64decode`, `directory.mkdir`, `other.is_dir`, `c.digest`, `time.time`, `active.append`.
    - Explicit exceptions include `ValueError`.
  - [124–164](../../supervisor/native_qa/node_server.py#L124) `dispatch(self, r)`
    - Calls include `time.time`, `base64.b64encode`, `hashlib.sha256`, `ValueError`, `build`, `self.config.get`, `self.create`, `self.destroy`, `self.load`.
    - Explicit exceptions include `ValueError`.
- [167–217](../../supervisor/native_qa/node_server.py#L167) `serve(config, stop_file=None)`
  - Calls include `ssl.create_default_context`, `tls.load_cert_chain`, `c.sha`, `sock.settimeout`, `config.get`, `service.recover`, `server.handle_request`, `service.dispatch`, `json.loads`.
  - Explicit exceptions include `ValueError`.

<a id="supervisor-native-qa-qemu-py"></a>
## [supervisor/native_qa/qemu.py](../../supervisor/native_qa/qemu.py)

Discovers QEMU tools, launches disposable guests and controls them through QMP.

Source description: Owned QEMU guests using an explicitly pinned portable or system toolchain.

- [13–27](../../supervisor/native_qa/qemu.py#L13) `toolchain(root=None)`
  - Calls include `os.environ.get`, `shutil.which`, `system.is_file`, `image.is_file`, `ValueError`, `sha`, `Path`.
  - Explicit exceptions include `ValueError`.
- [30–36](../../supervisor/native_qa/qemu.py#L30) `tools(spec)`
  - Calls include `toolchain`, `Path`, `ValueError`.
  - Explicit exceptions include `ValueError`.
- [39–42](../../supervisor/native_qa/qemu.py#L39) `port()`
  - Calls include `socket.socket`, `sock.bind`, `sock.getsockname`.
- [45–71](../../supervisor/native_qa/qemu.py#L45) `qmp(port_number, name, disk=None, quit=False)`
  - Calls include `socket.create_connection`, `sock.makefile`, `json.loads`, `stream.write`, `stream.readline`, `b.get`, `json.dumps`, `os.path.normcase`, `os.path.abspath`.
  - Explicit exceptions include `RuntimeError`, `ValueError`.
- [74–105](../../supervisor/native_qa/qemu.py#L74) `launch(directory, state, vm, memory, state_path)`
  - Calls include `vm.get`, `subprocess.run`, `state.update`, `state_path.write_text`, `share.is_dir`, `json.dumps`, `subprocess.Popen`, `tools`, `ValueError`.
  - Explicit exceptions include `ValueError`.
- [108–122](../../supervisor/native_qa/qemu.py#L108) `stop(state)`
  - Calls include `time.monotonic`, `subprocess.run`, `time.sleep`, `qmp`, `Path`, `RuntimeError`.
  - Explicit exceptions include `RuntimeError`.

<a id="supervisor-native-qa-remote-py"></a>
## [supervisor/native_qa/remote.py](../../supervisor/native_qa/remote.py)

Implements the authenticated TLS client for enrolled native nodes.

Source description: Mutually authenticated, bounded native node protocol.

- [15–26](../../supervisor/native_qa/remote.py#L15) **Connection**
  - [16–18](../../supervisor/native_qa/remote.py#L16) `__init__(self, host, port, server_name, context, timeout)`
  - [20–26](../../supervisor/native_qa/remote.py#L20) `connect(self)`
    - Calls include `socket.create_connection`, `sock.close`, `self._context.wrap_socket`.
- [29–93](../../supervisor/native_qa/remote.py#L29) **Node**
  - [32–34](../../supervisor/native_qa/remote.py#L32) `__init__(self, endpoint, platform)`
  - [36–54](../../supervisor/native_qa/remote.py#L36) `request(self, operation, payload, timeout=60)`
    - Calls include `ssl.create_default_context`, `context.load_cert_chain`, `json.dumps`, `conn.request`, `conn.getresponse`, `response.read`, `json.loads`, `conn.close`, `body.encode`.
    - Explicit exceptions include `RuntimeError`.
  - [56–74](../../supervisor/native_qa/remote.py#L56) `create(self, lease)`
    - Calls include `json.loads`, `path.read_bytes`, `c.sha`, `path.stat`, `c.identifier`, `result.get`, `hashlib.sha256`, `base64.b64encode`, `self.request`.
    - Explicit exceptions include `ValueError`.
  - [76–78](../../supervisor/native_qa/remote.py#L76) `execute(self, lease, action)`
    - Calls include `c.action`, `self.request`.
  - [80–84](../../supervisor/native_qa/remote.py#L80) `execute_job(self, lease, job, bundle=None)`
    - Calls include `guest_jobs.validate`, `json.loads`, `c.digest`, `self.request`.
  - [86–87](../../supervisor/native_qa/remote.py#L86) `ready(self, lease)`
    - Calls include `self.request`.
  - [89–90](../../supervisor/native_qa/remote.py#L89) `reset(self, lease)`
    - Calls include `self.request`.
  - [92–93](../../supervisor/native_qa/remote.py#L92) `destroy(self, lease)`
    - Calls include `self.request`.

<a id="supervisor-native-qa-setup-py"></a>
## [supervisor/native_qa/setup.py](../../supervisor/native_qa/setup.py)

Provides native setup diagnostics, authorized installation and smoke checks for registered capabilities.

Source description: Explicitly authorized, resumable native infrastructure setup.

- [19–20](../../supervisor/native_qa/setup.py#L19) `host()`
  - Calls include `platform.system`.
- [23–28](../../supervisor/native_qa/setup.py#L23) `run(args, *, env=None, input=None, timeout=300)`
  - Calls include `subprocess.run`, `p.stdout.strip`, `RuntimeError`, `Path`.
  - Explicit exceptions include `RuntimeError`.
- [31–93](../../supervisor/native_qa/setup.py#L31) `diagnostics(root, qemu_root=None)`
  - Calls include `existing.exists`, `shutil.disk_usage`, `platform.machine`, `ctypes.sizeof`, `os.access`, `shutil.which`, `ctypes.windll.kernel32.GlobalMemoryStatusEx`, `ctypes.byref`, `os.sysconf`.
  - Explicit exceptions include `OSError`.
- [96–110](../../supervisor/native_qa/setup.py#L96) `download(url, destination, algorithm, expected)`
  - Calls include `destination.with_suffix`, `hashlib.new`, `tmp.replace`, `tmp.unlink`, `url.startswith`, `urllib.request.urlopen`, `tmp.open`, `h.hexdigest`, `response.read`.
  - Explicit exceptions include `ValueError`.
- [113–131](../../supervisor/native_qa/setup.py#L113) `unpack(archive, destination)`
  - Extract only within a fresh managed directory.
  - Calls include `destination.mkdir`, `archive.name.endswith`, `zipfile.ZipFile`, `z.infolist`, `z.extractall`, `tarfile.open`, `t.extractall`, `path.is_relative_to`, `path.is_file`.
  - Explicit exceptions include `ValueError`.
- [134–165](../../supervisor/native_qa/setup.py#L134) `docker_install(system, authorize)`
  - Calls include `platform.freedesktop_os_release`, `key.parent.mkdir`, `source.write_text`, `tempfile.TemporaryDirectory`, `key.write_bytes`, `source.exists`, `os.geteuid`, `release.get`, `key.exists`.
  - Explicit exceptions include `ValueError`.
- [168–176](../../supervisor/native_qa/setup.py#L168) `desktop_host(enable, qemu_root=None)`
  - Validate the QEMU toolchain without enabling Windows Hyper-V.
  - Calls include `os.access`, `toolchain`, `host`, `ValueError`.
  - Explicit exceptions include `ValueError`.
- [179–205](../../supervisor/native_qa/setup.py#L179) `internal_switch(name, enable, address=None)`
  - Reuse a dedicated internal switch, or create one with explicit host authorization.
  - Calls include `c.identifier`, `ipaddress.IPv4Interface`, `run`.
- [208–271](../../supervisor/native_qa/setup.py#L208) `mobile(root, system, accept)`
  - Calls include `tools.mkdir`, `tempfile.TemporaryDirectory`, `appium.mkdir`, `env.pop`, `sdkmanager.with_name`, `final.exists`, `marker.write_text`, `sdkmanager.exists`, `sdkmanager.parent.parent.parent.mkdir`.
  - Explicit exceptions include `ValueError`.
- [274–298](../../supervisor/native_qa/setup.py#L274) `browser(root, authorize)`
  - Calls include `hashlib.sha256`, `source_hash.update`, `source_hash.hexdigest`, `image.startswith`, `run`, `web_smoke`, `ValueError`.
  - Explicit exceptions include `ValueError`.
- [301–339](../../supervisor/native_qa/setup.py#L301) `web_smoke(root, browser_image)`
  - Exercise the same Compose and assertion boundary used by candidate reviews.
  - Calls include `root.mkdir`, `tempfile.TemporaryDirectory`, `uuid.uuid4`, `c.digest`, `manager.acquire`, `manager.execute`, `manager.matches`, `Path`, `run`.
  - Explicit exceptions include `ValueError`.
- [342–402](../../supervisor/native_qa/setup.py#L342) `smoke_platform(root, platform, spec)`
  - Run an operator-provided known-good application in the actual provider.
  - Calls include `spec.get`, `manager.acquire`, `c.plan`, `manager.execute`, `assertion.update`, `c.digest`, `c.sha`, `manager.verify`, `manager.matches`.
  - Explicit exceptions include `ValueError`.
- [405–464](../../supervisor/native_qa/setup.py#L405) `enrolled_probe(root, platform, args)`
  - Retrieve only the fixed fixture from an authenticated, prepared companion.
  - Calls include `json.loads`, `base64.b64decode`, `artifact.write_bytes`, `saved.get`, `c.sha`, `json.dumps`, `provider.boot`, `node.request`, `provider.destroy`.
  - Explicit exceptions include `ValueError`.
- [467–517](../../supervisor/native_qa/setup.py#L467) `static_browser(root, browser=None)`
  - Prepare a pinned Playwright runtime and verify a real artifact and negative control.
  - Calls include `python.exists`, `tempfile.TemporaryDirectory`, `source.mkdir`, `shutil.which`, `c.digest`, `manager.acquire`, `manager.execute`, `manager.verify`, `source.iterdir`.
  - Explicit exceptions include `ValueError`.
- [520–686](../../supervisor/native_qa/setup.py#L520) `main(argv=None)`
  - Calls include `argparse.ArgumentParser`, `parser.add_argument`, `parser.parse_args`, `args.root.resolve`, `args.components.split`, `root.mkdir`, `marker.write_text`, `dict.fromkeys`, `parser.error`.
  - Explicit exceptions include `ValueError`.

<a id="supervisor-native-qa-vm-py"></a>
## [supervisor/native_qa/vm.py](../../supervisor/native_qa/vm.py)

Owns disposable VM boot, action forwarding, readiness and cleanup; BuildVM supports build-only guests.

Source description: Disposable Hyper-V and QEMU/KVM guests with authenticated guest agents.

- [16–20](../../supervisor/native_qa/vm.py#L16) `backend_for(vm)`
  - Calls include `vm.get`, `ValueError`.
  - Explicit exceptions include `ValueError`.
- [23–28](../../supervisor/native_qa/vm.py#L23) `file_hash(path)`
  - Calls include `hashlib.sha256`, `h.hexdigest`, `f.read`, `h.update`, `Path`.
- [31–177](../../supervisor/native_qa/vm.py#L31) **VM**
  - [34–37](../../supervisor/native_qa/vm.py#L34) `__init__(self, root, platform, backend)`
    - Calls include `self.root.mkdir`, `Path`.
  - [39–40](../../supervisor/native_qa/vm.py#L39) `directory(self, lease)`
    - Calls include `c.identifier`.
  - [42–46](../../supervisor/native_qa/vm.py#L42) `ps(self, script, **values)`
    - Calls include `subprocess.run`, `k.upper`, `values.items`.
  - [48–52](../../supervisor/native_qa/vm.py#L48) `create(self, lease)`
    - Calls include `node.create`, `json.loads`, `self.boot`.
  - [54–124](../../supervisor/native_qa/vm.py#L54) `boot(self, lease)`
    - Calls include `json.loads`, `directory.mkdir`, `state_path.write_text`, `c.sha`, `json.dumps`, `qemu.launch`, `time.time`, `shutil.copyfile`, `node.request`.
    - Explicit exceptions include `RuntimeError`, `ValueError`.
  - [126–128](../../supervisor/native_qa/vm.py#L126) `execute(self, lease, action)`
    - Calls include `json.loads`, `Node`, `self.directory`.
  - [130–132](../../supervisor/native_qa/vm.py#L130) `execute_job(self, lease, job, bundle=None)`
    - Calls include `json.loads`, `Node`, `self.directory`.
  - [134–136](../../supervisor/native_qa/vm.py#L134) `ready(self, lease)`
    - Calls include `json.loads`, `Node`, `self.directory`.
  - [138–155](../../supervisor/native_qa/vm.py#L138) `qmp_quit(self, path, name)`
    - Calls include `socket.socket`, `sock.settimeout`, `sock.connect`, `sock.makefile`, `json.loads`, `stream.readline`, `stream.write`, `json.dumps`, `command`.
    - Explicit exceptions include `RuntimeError`, `ValueError`.
  - [157–177](../../supervisor/native_qa/vm.py#L157) `destroy(self, lease)`
    - Calls include `json.loads`, `shutil.rmtree`, `path.exists`, `path.read_text`, `qemu.stop`, `self.directory`, `self.ps`, `self.qmp_quit`.
- [180–188](../../supervisor/native_qa/vm.py#L180) **BuildVM** — Boot a disposable build guest without installing an application.
  - [182–184](../../supervisor/native_qa/vm.py#L182) `create(self, lease)`
    - Calls include `self.boot`.
  - [186–188](../../supervisor/native_qa/vm.py#L186) `build(self, lease_id, payload)`
    - Calls include `json.loads`, `Node`, `self.directory`.

<a id="supervisor-native-qa-web-py"></a>
## [supervisor/native_qa/web.py](../../supervisor/native_qa/web.py)

Implements container web deployment, actions, reset and cleanup through Compose.

Source description: Docker Compose provider. Only operator-pinned images are admitted.

- [13–135](../../supervisor/native_qa/web.py#L13) **Compose**
  - [16–19](../../supervisor/native_qa/web.py#L16) `__init__(self, root, docker='docker', run=subprocess.run)`
    - Calls include `self.root.mkdir`, `Path`.
  - [21–26](../../supervisor/native_qa/web.py#L21) `command(self, args, timeout=90, payload=None)`
    - Calls include `self.run`, `RuntimeError`.
    - Explicit exceptions include `RuntimeError`.
  - [28–29](../../supervisor/native_qa/web.py#L28) `location(self, lease)`
    - Calls include `c.identifier`.
  - [31–34](../../supervisor/native_qa/web.py#L31) `compose(self, lease, args, **kwargs)`
    - Calls include `self.command`, `self.location`.
  - [36–79](../../supervisor/native_qa/web.py#L36) `create(self, lease)`
    - Calls include `json.loads`, `images.items`, `directory.mkdir`, `c.identifier`, `json.dumps`, `time.time`, `re.fullmatch`, `time.sleep`, `IMAGE.fullmatch`.
    - Explicit exceptions include `RuntimeError`, `ValueError`.
  - [81–103](../../supervisor/native_qa/web.py#L81) `execute(self, lease, action)`
    - Calls include `json.loads`, `json.dumps`, `states.splitlines`, `result.get`, `time.time`, `self.compose`, `ValueError`.
    - Explicit exceptions include `ValueError`.
  - [105–114](../../supervisor/native_qa/web.py#L105) `reset(self, lease)`
    - Calls include `json.loads`, `self.compose`, `self.ready`, `RuntimeError`.
    - Explicit exceptions include `RuntimeError`.
  - [116–124](../../supervisor/native_qa/web.py#L116) `ready(self, lease)`
    - Calls include `time.time`, `time.sleep`, `RuntimeError`, `self.compose`.
    - Explicit exceptions include `RuntimeError`.
  - [126–128](../../supervisor/native_qa/web.py#L126) `capture(self, lease, action)`
    - Calls include `json.loads`, `self.compose`, `self.execute`.
  - [130–135](../../supervisor/native_qa/web.py#L130) `destroy(self, lease)`
    - Calls include `path.exists`, `path.unlink`, `path.parent.rmdir`, `self.location`, `self.compose`.

### Host visual observation

`host_visual.execute` captures the owned QEMU display through QMP, retains
content-addressed framebuffer evidence and invokes host Windows OCR. Reviewed
visual actions are bound to the candidate and lease in `vm.execute_job`.
`guest_jobs.measured` verifies the screenshot hashes and recomputes each
assertion. The guest cannot supply the host result. The Windows and Linux QEMU paths on a Windows host support bounded keyboard input and visible text selection. Unsupported input or ambiguous OCR blocks the action. Linux live graphical acceptance requires a prepared guest with a working graphical session and QEMU Guest Agent.
