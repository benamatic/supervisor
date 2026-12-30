"""Durable, Supervisor-owned leases and evidence. State must be operator-owned."""
from contextlib import contextmanager
import json
import base64
import hashlib
from pathlib import Path
import sqlite3
import time
import uuid
from .locking import try_lock

from . import contracts as c
from . import guest_jobs
from . import capacity


def visual_observer(config):
    vm = config.get("vm", {})
    if vm.get("backend")=="sandbox":
        return "host_sandbox" if vm.get("version")==1 else "guest_sandbox"
    return "host_qmp"


class Manager:
    def __init__(self, root, providers, max_active=2, max_memory_mb=8192, readonly=False):
        self.root = Path(root).resolve()
        self.readonly = readonly
        if not readonly:
            self.root.mkdir(parents=True, exist_ok=True)
        self.providers = providers
        self._locks = {}
        if type(max_active) is not int or not 1 <= max_active <= 64 or max_memory_mb < 256:
            raise ValueError("Invalid native QA budget")
        self.max_active, self.max_memory_mb = max_active, max_memory_mb
        if readonly:
            return
        with self.db() as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS leases (
                    id TEXT PRIMARY KEY, project TEXT NOT NULL, platform TEXT NOT NULL,
                    config TEXT NOT NULL, candidate TEXT NOT NULL, state TEXT NOT NULL,
                    memory INTEGER NOT NULL, expires REAL NOT NULL, cancelled INTEGER NOT NULL DEFAULT 0);
                CREATE TABLE IF NOT EXISTS evidence (
                    id TEXT PRIMARY KEY, lease TEXT NOT NULL, digest TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS attempts (
                    seq INTEGER PRIMARY KEY AUTOINCREMENT, binding TEXT NOT NULL,
                    lease TEXT NOT NULL, started REAL NOT NULL, finished REAL, evidence TEXT);
                CREATE TABLE IF NOT EXISTS attempt_events (
                    seq INTEGER PRIMARY KEY AUTOINCREMENT, attempt INTEGER NOT NULL, phase TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS attempt_purposes (
                    attempt INTEGER PRIMARY KEY, purpose TEXT NOT NULL, resolution TEXT);
                CREATE TABLE IF NOT EXISTS attempt_errors (
                    attempt INTEGER PRIMARY KEY, detail TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS timings (
                    lease TEXT PRIMARY KEY, data TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS attempt_scopes (
                    attempt INTEGER PRIMARY KEY, project TEXT NOT NULL, platform TEXT NOT NULL,
                    candidate TEXT NOT NULL, test TEXT NOT NULL, plan TEXT NOT NULL,
                    boundary TEXT, environment TEXT, contract TEXT);
                CREATE INDEX IF NOT EXISTS scope_candidate ON attempt_scopes
                    (project,platform,candidate,test,plan);
                CREATE INDEX IF NOT EXISTS attempt_binding ON attempts(binding);
                CREATE INDEX IF NOT EXISTS event_attempt ON attempt_events(attempt,phase);
                CREATE INDEX IF NOT EXISTS lease_candidate ON leases(project,platform,candidate);
            """)

    def begin_attempt(self, project, platform, candidate, test_id, actions, config=None,
                      purpose="verification"):
        """Record an attempt before resolving the build or acquiring a runtime."""
        owner = uuid.uuid4().hex
        if purpose not in ("verification", "diagnostic", "corroboration", "repair"):
            raise ValueError("Invalid native attempt purpose")
        if not self.lock(owner):
            raise ValueError("Native attempt ownership unavailable")
        try:
            with self.db() as db:
                seq = db.execute("INSERT INTO attempts(binding,lease,started) VALUES (?,?,?)",
                    (c.digest([project, platform, candidate, test_id, actions]), owner, time.time())).lastrowid
                db.execute("INSERT INTO attempt_purposes(attempt,purpose) VALUES (?,?)", (seq, purpose))
                db.execute("INSERT INTO attempt_scopes(attempt,project,platform,candidate,test,plan,environment)"
                           " VALUES (?,?,?,?,?,?,?)",
                    (seq, project, platform, json.dumps(candidate, sort_keys=True), test_id,
                     c.digest(guest_jobs.plan(platform, actions)), c.digest(config) if config is not None else None))
            return seq, owner
        except BaseException:
            self.unlock(owner)
            raise

    def bind_attempt(self, attempt, config):
        with self.db() as db:
            db.execute("UPDATE attempt_scopes SET environment=? WHERE attempt=?", (c.digest(config), attempt[0]))

    def attempt_error(self, attempt, error):
        with self.db() as db:
            db.execute("INSERT OR REPLACE INTO attempt_errors VALUES (?,?)", (attempt[0], str(error)[:2000]))

    def finish_attempt(self, attempt, evidence=None):
        seq, owner = attempt
        try:
            with self.db() as db:
                db.execute("UPDATE attempts SET finished=?,evidence=? WHERE seq=? AND finished IS NULL",
                           (time.time(), evidence, seq))
        finally:
            self.unlock(owner)

    def reuse_attempt(self, attempt):
        """Discard the preflight reservation when an existing result is reused."""
        seq, owner = attempt
        try:
            with self.db() as db:
                db.execute("DELETE FROM attempt_scopes WHERE attempt=?", (seq,))
                db.execute("DELETE FROM attempt_purposes WHERE attempt=?", (seq,))
                db.execute("DELETE FROM attempts WHERE seq=? AND finished IS NULL", (seq,))
        finally:
            self.unlock(owner)

    @contextmanager
    def db(self):
        path = self.root / "native.sqlite"
        db = sqlite3.connect(path.as_uri() + "?mode=ro" if self.readonly else path,
                             uri=self.readonly, timeout=10)
        db.row_factory = sqlite3.Row
        try:
            yield db
            db.commit()
        except BaseException:
            db.rollback()
            raise
        finally:
            db.close()

    def lease(self, lease_id):
        c.identifier(lease_id)
        with self.db() as db:
            row = db.execute("SELECT * FROM leases WHERE id=?", (lease_id,)).fetchone()
        if not row:
            raise ValueError("Unknown native lease")
        return dict(row)

    def lock(self, lease_id):
        """An OS-held lock survives concurrent coordinators and releases on process exit."""
        if lease_id in self._locks:
            return False
        directory = self.root / "locks"
        directory.mkdir(exist_ok=True)
        stream = try_lock(directory / (c.identifier(lease_id) + ".lock"))
        if stream is None:
            return False
        self._locks[lease_id] = stream
        return True

    def unlock(self, lease_id):
        stream = self._locks.pop(lease_id, None)
        if stream:
            stream.close()

    def acquire(self, project, platform, candidate, config, memory_mb=2048, ttl=600):
        c.identifier(project)
        if platform not in self.providers or platform not in c.PLATFORMS:
            raise ValueError("Native provider unavailable")
        c.candidate_identity(candidate)
        recovery = config.get("recovery")
        if recovery and recovery.get("version") == 3:
            from .lease_budget import recovery_binding, validate_binding
            required = validate_binding(recovery_binding(recovery, config["vm"]["sha256"]))
            if ttl != required or platform not in ("windows", "linux"):
                raise ValueError("Native recovery requires its exact reviewed lease budget")
        elif type(ttl) is not int or not 1 <= ttl <= 3600:
            raise ValueError("Invalid native lease limits")
        if type(memory_mb) is not int or memory_mb < 256 or type(ttl) is not int:
            raise ValueError("Invalid lease limits")
        lease_id = uuid.uuid4().hex
        if not self.lock(lease_id):
            raise ValueError("Native lease ownership unavailable")
        try:
            with self.db() as db:
                db.execute("BEGIN IMMEDIATE")
                count, memory = db.execute(
                    "SELECT count(*), coalesce(sum(memory),0) FROM leases WHERE state != 'closed'").fetchone()
                if count >= self.max_active or memory + memory_mb > self.max_memory_mb:
                    raise ValueError("Native QA resource budget exhausted")
                expires = time.time() + ttl
                capacity.reserve(lease_id, self.root, memory_mb, expires)
                db.execute("INSERT INTO leases VALUES (?,?,?,?,?,'creating',?,?,0)",
                           (lease_id, project, platform, json.dumps(config, sort_keys=True),
                            json.dumps(candidate, sort_keys=True), memory_mb, expires))
        except BaseException:
            capacity.release(lease_id, self.root)
            self.unlock(lease_id)
            raise
        started = time.monotonic()
        try:
            self.timing(lease_id, acquired_at=time.time())
            deployment = self.providers[platform].create(self.lease(lease_id))
            provider = self.providers[platform]
            readiness = provider.ready(self.lease(lease_id)) if hasattr(provider, "ready") else None
            if readiness is False or isinstance(readiness, dict) and readiness.get("passed") is False:
                raise RuntimeError("Native application readiness failed")
            self.transition(lease_id, "creating", "ready")
            self.timing(lease_id, acquisition_seconds=round(time.monotonic() - started, 3), deployment=deployment,
                        readiness={"status": "passed" if readiness is not None else "provider_create",
                                   "observation": readiness},
                        deployment_seconds=(deployment or {}).get("deployment_seconds"))
        except BaseException as exc:
            detail = {"status": "failed", "error": str(exc)[:1000]}
            try:
                provider = self.providers[platform]
                if hasattr(provider, "capture"):
                    detail["capture"] = provider.capture(self.lease(lease_id), None)
            except Exception as capture_error:
                detail["capture_error"] = str(capture_error)[:1000]
            self.timing(lease_id, readiness=detail)
            self.transition(lease_id, "creating", "cleanup")
            self.cleanup(lease_id)
            raise
        return lease_id

    def transition(self, lease_id, old, new):
        with self.db() as db:
            changed = db.execute("UPDATE leases SET state=? WHERE id=? AND state=?",
                                 (new, lease_id, old)).rowcount
        if changed != 1:
            raise ValueError("Native lease state changed")

    def cancel(self, lease_id):
        self.lease(lease_id)
        with self.db() as db:
            db.execute("UPDATE leases SET cancelled=1 WHERE id=?", (lease_id,))

    def renew(self, lease_id, seconds):
        """Extend an active lease only after the provider acknowledges its deadline."""
        lease = self.lease(lease_id)
        if json.loads(lease["config"]).get("recovery"):
            raise ValueError("Reviewed recovery lease deadlines cannot be renewed")
        if (type(seconds) is not int or not 1 <= seconds <= 3600 or lease["cancelled"]
                or lease["state"] not in ("ready", "running") or lease["expires"] <= time.time()):
            raise ValueError("Native lease cannot be renewed")
        expires = time.time() + seconds
        if expires <= lease["expires"]:
            return lease
        provider = self.providers[lease["platform"]]
        if not hasattr(provider, "renew"):
            raise ValueError("Native provider does not support renewal")
        receipt = provider.renew(lease, expires)
        if receipt.get("expires") != expires:
            raise ValueError("Native renewal receipt differs")
        with self.db() as db:
            changed = db.execute("UPDATE leases SET expires=? WHERE id=? AND expires=? AND cancelled=0",
                                 (expires, lease_id, lease["expires"])).rowcount
            if changed != 1:
                raise ValueError("Native lease changed during renewal")
        capacity.renew(lease_id, self.root, expires)
        return self.lease(lease_id)

    def recovery_owner(self, lease_id, approval_sha256, *, begin=False, budget=60, restore=False, secondary=False):
        """Only the trusted coordinator can enter a reviewed recovery lifecycle."""
        from .recovery import RecoveryOperation
        from .vm import VM, BuildVM
        lease = self.lease(lease_id)
        provider = self.providers.get(lease["platform"])
        if (self.readonly or self.max_active != 1 or not isinstance(provider, VM) or isinstance(provider, BuildVM)
                or lease["state"] not in (("ready", "recovery") if begin else ("recovery",))
                or lease["cancelled"] or lease["expires"] - time.time() < budget
                or not capacity.exclusive(lease_id, self.root)):
            raise ValueError("Recovery requires a single active authorized lease with remaining operation budget")
        operation = RecoveryOperation(self.root, provider, lease, approval_sha256,
                                      lambda: self.authorize_recovery_effect(lease_id, lease), restore=restore, secondary=secondary)
        claim = lease_id not in self._locks
        if claim:
            if lease["state"] != "recovery" or not self.lock(lease_id):
                raise ValueError("Recovery lease ownership unavailable")
            if self.lease(lease_id) != lease:
                self.unlock(lease_id)
                raise ValueError("Recovery lease changed during ownership acquisition")
        try:
            operation.verify_approval()
        except BaseException:
            if claim:
                self.unlock(lease_id)
            raise
        return lease, operation

    def authorize_recovery_effect(self, lease_id, expected):
        live = self.lease(lease_id)
        if (lease_id not in self._locks or live["state"] != "recovery" or live["cancelled"]
                or live["expires"] <= time.time()
                or any(live[key] != expected[key] for key in ("config", "candidate", "expires"))
                or not capacity.exclusive(lease_id, self.root)):
            raise ValueError("Recovery authority changed before operation")

    def begin_recovery(self, lease_id, approval_sha256, *, restore=False, secondary=False):
        lease, operation = self.recovery_owner(lease_id, approval_sha256, begin=True, budget=180, restore=restore, secondary=secondary)
        operation.verify_media()
        operation.state()
        if lease["state"] == "ready" and operation.journal.exists():
            record = operation.load()
            if record["phase"] == "finished":
                return record
        if lease["state"] == "ready":
            self.transition(lease_id, "ready", "recovery")
        return operation.prepare()

    def recovery_step(self, lease_id, approval_sha256, step, *, restore=False, secondary=False):
        budget = 180 if step in ("boot_recovery", "boot_system") else 60
        if step in ("boot_system", "observe_system_stopped"):
            cfg = json.loads(self.lease(lease_id)["config"])
            if restore:
                from .recovery import plain_file
                path = self.root / "recovery-approvals" / (c.identifier(lease_id) + ("-restore-b.json" if secondary else "-restore.json"))
                plain_file(path)
                if hashlib.sha256(path.read_bytes()).hexdigest() != approval_sha256:
                    raise ValueError("Restore approval changed")
                contract = c.recovery_contract(json.loads(path.read_text(encoding="utf-8"))["contract"])
            else:
                contract = cfg.get("recovery") or {}
            if contract.get("version") in (2, 3):
                budget = max(budget, contract["target_logical_bytes"] / (32 * 1024**2) + 180)
                if budget > 3600:
                    raise ValueError("Logical verification exceeds supported operation budget")
        lease, operation = self.recovery_owner(lease_id, approval_sha256, begin=step == "finish", budget=budget, restore=restore, secondary=secondary)
        if lease["state"] == "ready" and operation.load()["phase"] != "finished":
            raise ValueError("Recovery completion must be reconciled by its owning lease")
        result = operation.step(step)
        if lease["state"] == "recovery" and step == "finish" and result["phase"] == "finished":
            self.authorize_recovery_effect(lease_id, lease)
            self.transition(lease_id, "recovery", "ready")
        return result

    def continue_recovery(self, lease_id, approval_sha256, candidate, plan_sha256, *, restore=False, secondary=False):
        """Continue only an exact reviewed owned recovery operation."""
        from .coordinator import continue_operation
        return continue_operation(self, lease_id, approval_sha256, candidate, plan_sha256, restore=restore, secondary=secondary)

    def timing(self, lease_id, **values):
        with self.db() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT data FROM timings WHERE lease=?", (lease_id,)).fetchone()
            data = json.loads(row[0]) if row else {}
            data.update(values)
            db.execute("INSERT OR REPLACE INTO timings VALUES (?,?)", (lease_id, json.dumps(data)))
        return data

    def execute(self, lease_id, test_id, actions, keep=False, stop=lambda: False, attempt=None,
                purpose="verification", fixture=None, source=None, files=None, prepared_visual=False):
        lease = self.lease(lease_id)
        own = attempt is None
        if own:
            attempt = self.begin_attempt(lease["project"], lease["platform"], json.loads(lease["candidate"]),
                test_id, actions, json.loads(lease["config"]), purpose=purpose)
        evidence = None
        try:
            evidence = self._execute(lease_id, test_id, actions, keep, stop, attempt, fixture, source, files,
                                     **({"prepared_visual": True} if prepared_visual else {}))
            return evidence
        finally:
            if own:
                self.finish_attempt(attempt, evidence)

    def reset(self, lease_id):
        """Restore the mutable state of a compatible lease and attest the reset."""
        lease = self.lease(lease_id)
        if lease["state"] == "recovery":
            raise ValueError("Recovery operation must finish before resetting the lease")
        provider = self.providers[lease["platform"]]
        started = time.monotonic()
        try:
            result = provider.reset(lease)
            if result is False or isinstance(result, dict) and result.get("passed") is False:
                raise RuntimeError("Native reset failed")
            health = provider.ready(lease) if hasattr(provider, "ready") else None
            if health is False or isinstance(health, dict) and health.get("passed") is False:
                raise RuntimeError("Native readiness failed after reset")
            return self.timing(lease_id, reset_seconds=round(time.monotonic() - started, 3),
                               reset={"status": "passed", "readiness": health})
        except Exception as exc:
            self.timing(lease_id, reset={"status": "failed", "error": str(exc)[:1000]})
            raise

    def _execute(self, lease_id, test_id, actions, keep, stop, attempt, fixture, source, files, prepared_visual=False):
        c.identifier(test_id)
        lease = self.lease(lease_id)
        actions = guest_jobs.plan(lease["platform"], actions)
        provider = self.providers[lease["platform"]]

        def execution_budget():
            return (
                actions["timeout"] * (2 if actions.get("probe") else 1) + 120
                if isinstance(actions, dict)
                else 0
            )

        budget = execution_budget()

        def renew_lease(budget, provider, lease):
            if budget and lease["expires"] - time.time() < budget:
                if hasattr(provider, "renew"):
                    lease = self.renew(lease_id, min(3600, budget + 30))
                else:
                    raise ValueError("Native lease cannot cover the guest operation")
            return lease

        lease = renew_lease(budget, provider, lease)
        with self.db() as db:
            purpose_row = db.execute("SELECT purpose FROM attempt_purposes WHERE attempt=?",
                                     (attempt[0],)).fetchone()
        purpose = purpose_row["purpose"] if purpose_row else "verification"
        self.transition(lease_id, "ready", "running")
        started = time.time()
        results, diagnostics = [], {}
        status, last_action = "inconclusive", None

        def _execute_cancelled(lease):
            return stop() or self.lease(lease_id)["cancelled"] or time.time() >= lease["expires"]

        def execute_provider(provider, bundle, purpose, VM, lease):
            return provider.execute_job(
                self.lease(lease_id),
                actions,
                bundle=bundle,
                purpose=purpose,
                **({"already_launched": True} if prepared_visual else {}),
                **(
                    {
                        "interrupted": lambda: (
                            stop() or self.lease(lease_id)["cancelled"] or time.time() >= lease["expires"]
                        )
                    }
                    if isinstance(provider, VM) and actions.get("visual_actions")
                    else {}
                ),
            )

        def validate_receipt(purpose, lease, results):
            if receipt.get("files_sha256") != (c.digest(files) if bundle else None):
                raise ValueError("Guest source receipt differs")
            live = self.lease(lease_id)
            if stop() or live["cancelled"] or time.time() >= live["expires"]:
                raise ValueError("Guest operation cancelled or expired")
            verdict = guest_jobs.measured(actions, receipt, purpose, observer=visual_observer(json.loads(lease["config"])))
            if receipt.get("candidate") != json.loads(lease["candidate"]) or receipt.get("lease") != lease_id:
                raise ValueError("Guest receipt binding differs")
            results.append({"operation": "guest_test", "receipt": receipt})
            status = "inconclusive" if verdict is None else "passed" if verdict else "failed"
            return live, status

        def stop_requested(live):
            return stop() or live["cancelled"] or time.time() >= live["expires"]

        def has_complete_observation(actual, result):
            return (
                isinstance(actual, str)
                and not result.get("error")
                and result.get("actual_complete", True)
                and not result.get("ambiguous")
            )

        def observe_action(item, result, actual, observed):
            if item["operation"] == "assert":
                expected = item["expected"]
                result["passed"] = bool(
                    observed
                    and {
                        "equal": actual == expected,
                        "contains": expected in actual if observed else False,
                        "not_equal": actual != expected,
                    }[item["operator"]]
                )
                # Bind the measured outcome to the approved assertion on the host.
                result["assertion"] = {k: item[k] for k in ("selector", "operator", "expected")}
            elif item["operation"] == "http_assert":
                measured = c.http_assertion_result(item, result)
                observed = measured is not None
                result["passed"] = measured is True
                result["assertion"] = {k: v for k, v in item.items() if k != "operation"}
                result["actual"] = {"status": result.get("status")}
                if "expected_body" in item:
                    result["actual"]["body"] = result.get("body")
            elif item["operation"] == "http_parallel_assert":
                measured = c.parallel_assertion_result(item, result)
                observed = measured is not None
                result["passed"] = measured is True
                result["assertion"] = item["requests"]
            return observed

        def assertion_status(assertion, observed):
            return "failed" if assertion and observed else "inconclusive"

        try:
            if isinstance(actions, dict):
                if _execute_cancelled(lease):
                    status = "cancelled"
                else:
                    import tempfile
                    from pathlib import Path
                    with tempfile.TemporaryDirectory() as temp:
                        bundle = guest_jobs.source_bundle(source, files, Path(temp) / "source.zip")
                        from .vm import VM
                        receipt = execute_provider(provider, bundle, purpose, VM, lease)
                    live, status = validate_receipt(purpose, lease, results)
            for item in ([] if isinstance(actions, dict) else actions):
                last_action = item
                live = self.lease(lease_id)
                if stop_requested(live):
                    status = "cancelled"
                    break
                result = dict(provider.execute(live, item))
                result["operation"] = item["operation"]
                actual = result.get("actual")
                observed = (has_complete_observation(actual, result))
                assertion = item["operation"] in ("assert", "http_assert", "http_parallel_assert")
                observed = observe_action(item, result, actual, observed)
                results.append(result)
                if result.get("passed") is not True:
                    status = assertion_status(assertion, observed)
                    break
            else:
                if not isinstance(actions, dict):
                    status = "passed"
        except Exception as exc:
            diagnostics["exception"] = str(exc)[:2000]
            status = "inconclusive"
        interaction_seconds = round(time.time() - started, 3)

        def missing_actions(lease, diagnostics):
            return (
                not isinstance(actions, dict)
                and "logs" in c.OPERATIONS[lease["platform"]]
                and "runtime" not in diagnostics
            )

        if status != "passed":
            diagnostics["last_action"] = last_action
            # Only reviewed read-only adapter operations are used for capture.
            try:
                if hasattr(provider, "capture"):
                    diagnostics["runtime"] = provider.capture(lease, last_action)
            except Exception as exc:
                diagnostics["capture_error"] = str(exc)[:1000]
            if missing_actions(lease, diagnostics):
                try:
                    diagnostics["logs"] = provider.execute(lease, {"operation": "logs"})
                except Exception as exc:
                    diagnostics["logs_error"] = str(exc)[:1000]
            if last_action and last_action.get("selector"):
                try:
                    diagnostics["state"] = provider.execute(lease, {"operation": "state",
                                                                  "selector": last_action["selector"]})
                except Exception as exc:
                    diagnostics["state_error"] = str(exc)[:1000]
        cleanup = {"status": "retained" if keep else "pending"}
        try:
            if keep:
                self.transition(lease_id, "running", "ready")
            else:
                self.transition(lease_id, "running", "cleanup")
                self.cleanup(lease_id)
                cleanup["status"] = "passed"
        except Exception as exc:
            cleanup = {"status": "failed", "error": str(exc)[:1000]}
            status = "inconclusive"
        evidence = {"lease": lease_id, "project": lease["project"], "platform": lease["platform"],
                    "candidate": json.loads(lease["candidate"]), "environment": c.digest(json.loads(lease["config"])),
                    "test": test_id, "plan": c.digest(actions), "status": status,
                    "purpose": purpose, "fixture": fixture,
                    "diagnostics": diagnostics, "cleanup": cleanup,
                    "deployment": self.timing(lease_id).get("deployment"),
                    "execution": provider.execution_kind, "results": results,
                    "started": started, "finished": time.time(),
                    "timings": self.timing(lease_id, interaction_seconds=interaction_seconds,
                                           execution_seconds=round(time.time() - started, 3))}
        evidence_id = uuid.uuid4().hex
        if isinstance(actions, dict):
            name = evidence_id + "-job.json"
            raw = json.dumps(actions, sort_keys=True, ensure_ascii=False).encode("utf-8")
            (self.root / name).write_bytes(raw)
            evidence["job_source"] = {"name": name, "sha256": hashlib.sha256(raw).hexdigest()}

        def check_artifacts(artifacts):
            if not isinstance(artifacts, list) or len(artifacts) > 8:
                raise ValueError("Invalid guest evidence")

        def store_artifacts(artifacts, relative, evidence_id, receipt):
            nonlocal name, raw
            for n, artifact in enumerate(artifacts):
                relative(artifact["path"])
                raw = base64.b64decode(artifact["base64"], validate=True)
                if len(raw) > 1024 * 1024:
                    raise ValueError("Guest artifact exceeds limit")
                name = f"{evidence_id}-guest-{n}.bin"
                (self.root / name).write_bytes(raw)
                receipt["artifacts"].append(
                    {"name": name, "path": artifact["path"], "sha256": hashlib.sha256(raw).hexdigest()}
                )

        def verify_png(raw):
            if not raw.startswith(b"\x89PNG\r\n\x1a\n") or len(raw) > 8 * 1024 * 1024:
                raise ValueError("Invalid screenshot artifact")

        for index, result in enumerate(results):
            if result.get("operation") == "guest_test":
                receipt = result["receipt"]
                artifacts = receipt.pop("artifacts", [])
                receipt["artifacts"] = []
                try:
                    check_artifacts(artifacts)
                    from .build import relative
                    store_artifacts(artifacts, relative, evidence_id, receipt)
                except (ValueError, OSError, KeyError) as exc:
                    diagnostics["artifact_error"] = str(exc)[:1000]
                    evidence["status"] = "inconclusive"
            if "png_base64" in result:
                try:
                    raw = base64.b64decode(result.pop("png_base64"), validate=True)
                    verify_png(raw)
                    name = f"{evidence_id}-{index}.png"
                    (self.root / name).write_bytes(raw)
                    result["artifact"] = {"name": name, "sha256": hashlib.sha256(raw).hexdigest()}
                except (ValueError, OSError) as exc:
                    diagnostics["artifact_error"] = str(exc)[:1000]
                    evidence["status"] = "inconclusive"
        path = self.root / (evidence_id + ".json")
        path.write_text(json.dumps(evidence, sort_keys=True), encoding="utf-8")
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        with self.db() as db:
            db.execute("INSERT INTO evidence VALUES (?,?,?)", (evidence_id, lease_id, digest))
        return evidence_id

    def verify(self, evidence_id, *, project, platform, candidate, config, test_id, actions):
        binding = dict(project=project, platform=platform, candidate=candidate,
                       config=config, test_id=test_id, actions=actions)
        return (self.matches(evidence_id, **binding, failed=False)
                and self.current(evidence_id, **binding))

    def evidence_config(self, evidence_id):
        """Read the originating runtime binding for a recorded observation."""
        c.identifier(evidence_id)
        with self.db() as db:
            row = db.execute("SELECT l.config FROM evidence e JOIN leases l ON l.id=e.lease WHERE e.id=?",
                             (evidence_id,)).fetchone()
        return json.loads(row[0]) if row else None

    def latest_attempt(self, *, project, platform, candidate, config, test_id, actions, exclude=None):
        """Select the current exact-input attempt, including unfinished or failed preflight."""
        with self.db() as db:
            return db.execute("""SELECT a.* FROM attempt_scopes s
                JOIN attempts a ON a.seq=s.attempt
                WHERE s.project=? AND s.platform=? AND s.candidate=? AND s.test=? AND s.plan=?
                AND (s.environment IS NULL OR s.environment=?) AND a.seq != ?
                AND NOT EXISTS (SELECT 1 FROM attempt_events ev WHERE ev.attempt=a.seq AND ev.phase='reuse')
                ORDER BY (a.finished IS NULL) DESC, a.finished DESC, a.seq DESC LIMIT 1""",
                (project, platform, json.dumps(candidate, sort_keys=True), test_id,
                 c.digest(guest_jobs.plan(platform, actions)), c.digest(config), exclude or -1)).fetchone()

    def current(self, evidence_id, **binding):
        row = self.latest_attempt(**binding)
        return bool(row and row["finished"] is not None and row["evidence"] == evidence_id)

    def find_verified(self, exclude=None, **binding):
        row = self.latest_attempt(exclude=exclude, **binding)
        if row and row["finished"] is not None and row["evidence"]:
            if self.matches(row["evidence"], **binding, failed=False):
                return row["evidence"]
        return None

    def has_candidate_test(self, project, platform, candidate, test_id, actions):
        with self.db() as db:
            return db.execute("""SELECT 1 FROM attempt_scopes WHERE project=? AND platform=? AND candidate=?
                AND test=? AND plan=? LIMIT 1""",
                (project, platform, json.dumps(candidate, sort_keys=True), test_id,
                 c.digest(guest_jobs.plan(platform, actions)))).fetchone() is not None

    def describe(self, evidence_id):
        c.identifier(evidence_id)
        with self.db() as db:
            row = db.execute("SELECT lease,digest FROM evidence WHERE id=?", (evidence_id,)).fetchone()
            if not row:
                raise ValueError("Unknown native evidence")
            timing = db.execute("SELECT data FROM timings WHERE lease=?", (row["lease"],)).fetchone()
        raw = (self.root / (evidence_id + ".json")).read_bytes()
        if hashlib.sha256(raw).hexdigest() != row["digest"]:
            raise ValueError("Native evidence changed")
        data = json.loads(raw)
        lease_timing = json.loads(timing[0]) if timing else {}
        timings = dict(data.get("timings", {}))
        if "cleanup_seconds" in lease_timing:
            timings["cleanup_seconds"] = lease_timing["cleanup_seconds"]
        return {"lease": data["lease"], "candidate": data["candidate"], "platform": data["platform"],
                "environment": data["environment"], "execution": data["execution"],
                "status": data["status"],
                "purpose": data.get("purpose", "verification"), "fixture": data.get("fixture"),
                "diagnostics": data.get("diagnostics"), "cleanup": data.get("cleanup"),
                "artifact": str(self.root / (evidence_id + ".json")),
                "assertions": [{"expected": r["assertion"], "actual": r.get("actual"), "passed": r["passed"]}
                               for r in data["results"] if "assertion" in r],
                "attachments": [a for r in data["results"] if r.get("operation") == "guest_test"
                                for a in r["receipt"].get("artifacts", [])],
                "timings": timings}

    def matches(self, evidence_id, *, project, platform, candidate, config, test_id, actions, failed):
        if not isinstance(evidence_id, str) or not c.IDENTIFIER.fullmatch(evidence_id):
            return False
        with self.db() as db:
            row = db.execute("""SELECT e.digest,t.data,l.state FROM evidence e JOIN leases l ON l.id=e.lease
                                LEFT JOIN timings t ON t.lease=e.lease WHERE e.id=?""", (evidence_id,)).fetchone()
            has_purposes = db.execute("SELECT 1 FROM sqlite_master WHERE name='attempt_purposes'").fetchone()
            purpose = db.execute("""SELECT p.purpose FROM attempts a JOIN attempt_purposes p
                                    ON p.attempt=a.seq WHERE a.evidence=?""", (evidence_id,)).fetchone() if has_purposes else None
        if not row or row["state"] != "closed":
            return False

        def acceptable_status(data):
            return not failed and (
                not purpose
                or purpose[0] not in ("verification", "repair")
                or data.get("purpose") != purpose[0]
            )

        def native_execution(data):
            return (
                data["execution"] == "native"
                and data["project"] == project
                and data["platform"] == platform
                and data["candidate"] == candidate
                and data["environment"] == c.digest(config)
                and data["test"] == test_id
                and data["plan"] == c.digest(guest_jobs.plan(platform, actions))
            )

        def match_artifact(data):
            nonlocal common
            if "artifact_sha256" in config:
                deployment = data.get("deployment") or {}
                common = (
                    common
                    and deployment.get("platform") == platform
                    and deployment.get("artifact_sha256") == config["artifact_sha256"]
                )
            return (
                common
                and data["status"] == ("failed" if failed else "passed")
                and (
                    self.guest_observed(actions, data, failed, config)
                    if isinstance(actions, dict)
                    else c.observed_results(actions, data["results"], failed=failed)
                )
            )

        try:
            if row["data"] and json.loads(row["data"]).get("cleanup", {}).get("status") == "failed":
                return False
            raw = (self.root / (evidence_id + ".json")).read_bytes()
            if hashlib.sha256(raw).hexdigest() != row["digest"]:
                return False
            data = json.loads(raw)
            if acceptable_status(data):
                return False
            if isinstance(actions, dict):
                source = data.get("job_source", {})
                if source.get("name") != evidence_id + "-job.json":
                    return False
                raw_job = (self.root / source["name"]).read_bytes()
                if hashlib.sha256(raw_job).hexdigest() != source["sha256"] or json.loads(raw_job) != actions:
                    return False
            for result in data["results"]:
                if result.get("operation") == "guest_test":
                    artifacts = result["receipt"].get("artifacts", [])
                    if not isinstance(artifacts, list) or len(artifacts) > 8:
                        return False
                    for n, attachment in enumerate(artifacts):
                        if (attachment["name"] != f"{evidence_id}-guest-{n}.bin"
                                or hashlib.sha256((self.root / attachment["name"]).read_bytes()).hexdigest()
                                   != attachment["sha256"]):
                            return False
                artifact = result.get("artifact")
                if artifact:
                    if artifact["name"] not in {f"{evidence_id}-{i}.png" for i in range(len(data["results"]))}:
                        return False
                    if hashlib.sha256((self.root / artifact["name"]).read_bytes()).hexdigest() != artifact["sha256"]:
                        return False
            common = (native_execution(data))
            return match_artifact(data)
        except (OSError, ValueError, KeyError, TypeError):
            return False

    @staticmethod
    def guest_observed(job, data, failed, config):
        rows = data["results"]
        if len(rows) != 1 or rows[0].get("operation") != "guest_test":
            return False
        receipt = rows[0]["receipt"]
        return (receipt.get("candidate") == data["candidate"] and receipt.get("lease") == data["lease"]
                and guest_jobs.measured(job, receipt, purpose=data.get("purpose", "verification"),
                                        observer=visual_observer(config)) is (not failed))

    def cleanup(self, lease_id):
        lease = self.lease(lease_id)
        request = self.root / "recovery-requests" / (c.identifier(lease_id) + ".json")
        journal = self.root / "recovery-data" / c.identifier(lease_id) / "operation.json"
        if request.exists():
            marker = json.loads(request.read_text(encoding="utf-8"))
            if (marker.get("lease") != lease_id or marker.get("phase") not in ("observing", "completed")
                    or not journal.exists()):
                raise ValueError("Interrupted recovery trigger requires reviewed reconciliation")
        restore_journal = journal.with_name("restore-operation.json")
        if restore_journal.exists():
            restore = json.loads(restore_journal.read_text(encoding="utf-8"))
            if restore.get("phase") != "finished" or restore.get("lease") != lease_id:
                raise ValueError("Interrupted restore requires reviewed reconciliation")
        if journal.exists():
            record = json.loads(journal.read_text(encoding="utf-8"))
            if (record.get("phase") != "finished" or record.get("lease") != lease_id
                    or record.get("product_verified") is not False
                    or record.get("candidate") != json.loads(lease["candidate"])
                    or record.get("contract") != json.loads(lease["config"]).get("recovery")):
                raise ValueError("Unfinished recovery operation requires reconciliation; owned resources retained")
        started = time.monotonic()
        # Claim cleanup so two recovery processes cannot destroy the same resource.
        self.transition(lease_id, "cleanup", "destroying")
        try:
            provider = self.providers[lease["platform"]]
            # An interrupted lease may predate a change in the preferred provider.
            if lease["platform"]=="windows":
                from .vm import VM, backend_for
                if isinstance(provider, VM):
                    vm = json.loads(lease["config"])["vm"]
                    if vm.get("backend")=="sandbox":
                        from .sandbox import Sandbox
                        provider = Sandbox(self.root/"sandboxes","windows","sandbox")
                    elif provider.backend=="sandbox":
                        provider = VM(self.root/"vms","windows",backend_for(vm))
            def authorize_cleanup():
                live = self.lease(lease_id)
                if (lease_id not in self._locks or live["state"] != "destroying"
                        or any(live[k] != lease[k] for k in ("config", "candidate", "expires"))):
                    raise ValueError("Native cleanup ownership changed")
            if hasattr(provider, "destroy_authorized"):
                provider.destroy_authorized(lease, authorize_cleanup)
            else:
                provider.destroy(lease)
        except BaseException:
            self.timing(lease_id, cleanup={"status": "failed"})
            self.transition(lease_id, "destroying", "cleanup")
            self.unlock(lease_id)
            raise
        self.transition(lease_id, "destroying", "closed")
        capacity.release(lease_id, self.root)
        self.timing(lease_id, cleanup_seconds=round(time.monotonic() - started, 3))
        self.unlock(lease_id)

    def close(self, lease_id):
        self.transition(lease_id, "ready", "cleanup")
        self.cleanup(lease_id)

    @staticmethod
    def finish_abandoned(db, owner):
        db.execute("""INSERT OR IGNORE INTO attempt_errors(attempt,detail)
                      SELECT seq,'Interrupted before recording a result' FROM attempts
                      WHERE lease=? AND finished IS NULL""", (owner,))
        db.execute("UPDATE attempts SET finished=? WHERE lease=? AND finished IS NULL",
                   (time.time(), owner))

    def recover(self, preserve=()):
        if not self.readonly:
            # A crash after closing a lease can leave its host reservation.
            with self.db() as db:
                closed = db.execute("SELECT id FROM leases WHERE state='closed'").fetchall()
            for row in closed:
                capacity.release(row["id"], self.root)
            for identity in capacity.owned(self.root):
                if not self.lock(identity):
                    continue
                try:
                    with self.db() as db:
                        exists = db.execute("SELECT 1 FROM leases WHERE id=?", (identity,)).fetchone()
                    if not exists:
                        capacity.release(identity, self.root)
                finally:
                    self.unlock(identity)
        with self.db() as db:
            pending = db.execute("SELECT DISTINCT lease FROM attempts WHERE finished IS NULL").fetchall()
            rows = db.execute("SELECT id,state FROM leases WHERE state != 'closed'").fetchall()
        for row in pending:
            owner = row["lease"]
            if self.lock(owner):
                try:
                    with self.db() as db:
                        self.finish_abandoned(db, owner)
                finally:
                    self.unlock(owner)
        errors = []
        for row in rows:
            if row["id"] in preserve:
                continue
            if not self.lock(row["id"]):
                continue
            try:
                lease = self.lease(row["id"])
                if lease["state"] == "closed":
                    continue
                if (self.root / "recovery-requests" / (c.identifier(row["id"]) + ".json")).exists():
                    request = json.loads((self.root / "recovery-requests" / (row["id"] + ".json")).read_text(encoding="utf-8"))
                    if request.get("phase") != "completed":
                        errors.append({"lease": row["id"], "error": "Owned recovery requires reviewed reconciliation"})
                        continue
                if lease["state"] == "recovery":
                    errors.append({"lease": row["id"], "error": "Interrupted owned recovery requires reviewed continuation; target and repository retained"})
                    continue
                if lease["state"] == "destroying":
                    self.transition(row["id"], "destroying", "cleanup")
                elif lease["state"] != "cleanup":
                    self.transition(row["id"], lease["state"], "cleanup")
                self.cleanup(row["id"])
            except Exception as exc:
                errors.append({"lease": row["id"], "error": str(exc)})
            finally:
                self.unlock(row["id"])
        return errors

    def status(self):
        with self.db() as db:
            leases = [dict(r) for r in db.execute(
                "SELECT id,project,platform,state,memory,expires,cancelled FROM leases WHERE state != 'closed'")]
            count = db.execute("SELECT count(*) FROM evidence").fetchone()[0]
        for lease in leases:
            if lease["state"] != "recovery":
                continue
            journal = self.root / "recovery-data" / c.identifier(lease["id"]) / "operation.json"
            try:
                record = json.loads(journal.read_text(encoding="utf-8"))
                if record["lease"] != lease["id"]:
                    raise ValueError("Recovery journal lease differs")
                lease["recovery"] = {"phase": record["phase"], "operation_id": record["contract"]["operation_id"],
                                     "product_verified": False}
            except (OSError, ValueError, KeyError, TypeError):
                lease["recovery"] = {"phase": "reconciliation_required", "product_verified": False}
        return {"leases": leases, "evidence_count": count, "max_active": self.max_active,
                "max_memory_mb": self.max_memory_mb}
