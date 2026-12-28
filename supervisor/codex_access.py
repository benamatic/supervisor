"""Construct fail-closed Codex permission profiles for disposable workspaces."""
import hashlib
import json
from pathlib import Path
import re
import subprocess
import tempfile

import agent_settings


def failure_kind(stderr):
    text = (stderr or "").lower()
    if "database" in text and any(s in text for s in ("session table", "migration", "corrupt")):
        return "local-database"
    if any(s in text for s in ("unknown option", "unrecognized option", "unexpected argument")):
        return "unsupported-cli"
    if "executable unavailable" in text or "not recognized as" in text:
        return "missing-cli"
    if any(word in text for word in ("rate limit", "429", "too many requests", "usage limit")):
        return "rate-limited"
    if any(word in text for word in ("unauthorized", "expired_secret_key", "not logged in", "authentication", "401")):
        return "authentication"
    return "error"


def event_summary(path):
    """Read terminal and accounting fields together from the native event stream."""
    usage, agents, model = {}, set(), None
    cost = native_hash = observed_provider = None
    terminal = False
    with Path(path).open(encoding="utf-8-sig", errors="replace") as stream:
        for line in stream:
            try:
                item = json.loads(line)
                kind = item.get("type")
                if kind == "thread.started" and isinstance(item.get("thread_id"), str):
                    agents.add(item["thread_id"])
                if isinstance(item.get("model"), str):
                    model = item["model"][:128]
                if kind == "turn.completed":
                    terminal = True
                    native_hash = item.get("native_events_sha256")
                    observed_provider = item.get("observed_provider")
                    value = item.get("cost_usd")
                    if type(value) in (int, float) and 0 <= value < 1e12:
                        cost = value
                    if isinstance(item.get("usage"), dict):
                        usage = {k: v for k, v in item["usage"].items()
                                 if k in ("input_tokens", "cached_input_tokens", "output_tokens")
                                 and type(v) is int and v >= 0}
            except (ValueError, AttributeError):
                continue
    return {"usage": usage, "agents": agents, "model": model, "observed_provider": observed_provider,
            "terminal": terminal, "cost_usd": cost, "native_events_sha256": native_hash}


def event_accounting(path):
    measured = event_summary(path)
    return measured["usage"], measured["agents"], measured["model"]


class PlanningInvocationError(RuntimeError):
    def __init__(self, returncode, stderr):
        self.kind = failure_kind(stderr)
        self.returncode = returncode
        super().__init__(f"Native planning {self.kind} (exit {returncode})")


def planning_request(config, workspace, output, prompt, *, schema_args=(), timeout=300, should_stop=lambda: False):
    """Use the common read-only permissions and failure classification for planning."""
    argv = command(config, workspace) + ["--skip-git-repo-check", *schema_args,
                                         "--output-last-message", str(output), "-"]
    from runner import run_owned
    # Use the same process-tree ownership and cancellation boundary as execution.
    with tempfile.TemporaryDirectory(prefix="supervisor-invocation-") as directory:
        root = Path(directory)
        stdin, stdout, stderr = (root / name for name in ("stdin", "stdout", "stderr"))
        stdin.write_text(prompt, encoding="utf-8")
        try:
            code = run_owned(argv, cwd=Path(workspace), stdin_path=stdin, stdout_path=stdout,
                             stderr_path=stderr, env=None, should_stop=should_stop, timeout=timeout)
        except TimeoutError as exc:
            raise subprocess.TimeoutExpired(argv, timeout) from exc
        if code:
            with stderr.open("rb") as stream:
                diagnostic = stream.read(65536).decode("utf-8", errors="replace")
            raise PlanningInvocationError(code, diagnostic)
        usage, agents, model = event_accounting(stdout) if stdout.is_file() else ({}, set(), None)
        return {"usage": usage or None, "agent_id": next(iter(agents)) if len(agents) == 1 else None,
                "model": model}


def verified_native_file(path, state_root):
    """Grant reviewers only the exact files authenticated by native state."""
    import sqlite3
    from native_qa import contracts as c
    root = (Path(state_root) / "native-qa").resolve()
    try:
        relative = path.relative_to(root)
        parts = relative.parts
        if len(parts) == 3 and parts[0] == "builds" and parts[2] == "receipt.json":
            data = json.loads(path.read_text(encoding="utf-8"))
            return parts[1] == data["key"] == c.digest([data["candidate"], data["recipe"]])
        if len(parts) != 1 or not (match := re.fullmatch(r"([0-9a-f]{32})(?:-job)?\.json", parts[0])):
            return False
        db_path = root / "native.sqlite"
        with sqlite3.connect(db_path.as_uri() + "?mode=ro", uri=True) as db:
            row = db.execute("SELECT digest FROM evidence WHERE id=?", (match[1],)).fetchone()
        receipt = root / (match[1] + ".json")
        raw = receipt.read_bytes()
        if not row or hashlib.sha256(raw).hexdigest() != row[0]:
            return False
        if path == receipt:
            return True
        job = json.loads(raw).get("job_source", {})
        return job.get("name") == path.name and hashlib.sha256(path.read_bytes()).hexdigest() == job.get("sha256")
    except (ValueError, KeyError, OSError, sqlite3.Error):
        return False


def review_artifact(path, cycle_dir, run_root):
    """Recognize only supervisor-authored review files in this cycle."""
    if not cycle_dir or not run_root:
        return False
    cycle = Path(cycle_dir).resolve()
    if cycle.parent != Path(run_root).resolve() or not re.fullmatch(r"cycle-\d{6}-[0-9a-f]{8}", cycle.name):
        return False
    names = {"changes.json", "changes.patch", "research-sources.json", "task-contract.json", "scope-review.json"}
    names.update(phase + ".correction.result.json" for phase in ("synthesize", "design_review"))
    names.add("design_review.result.json")
    names.update(phase + ".result.json" for phase in ("plan", "research", "review", "synthesize", "repair",
                                                      "preflight", "integrate", "verify", "qa", "close"))
    return path.parent == cycle and path.name in names




def candidate_call_log(call, expected):
    """A completed execution has a log; an operational error may precede log creation."""
    if not call.get("log_sha256"):
        if call.get("status") == "inconclusive" and call.get("error") and (
                not call.get("log") or Path(call["log"]).resolve() == expected.resolve()):
            return None
        raise ValueError("Protected candidate call log missing")
    path = Path(call["log"]).resolve(strict=True)
    if path != expected.resolve() or hashlib.sha256(path.read_bytes()).hexdigest() != call["log_sha256"]:
        raise ValueError("Protected candidate call evidence changed")
    return path


def project_check_evidence(summary, cycle_dir):
    """Verify one evidence graph, reading shared immutable inputs once per call."""
    return _project_check_evidence(summary, cycle_dir, {})[2]


def _verify_prior_record(old, document):
    if {k: v for k, v in old.items() if k != "reused_from"} != {
        k: v for k, v in document.items() if k != "reused_from"
    }:
        raise ValueError("Retained check summary differs")


def _verify_original_command(old, index, result):
    original = next((r for r in old["results"] if r.get("check_index") == index), None)
    if original is None or {k: v for k, v in original.items() if k != "reused_from"} != {
        k: v for k, v in result.items() if k != "reused_from"
    }:
        raise ValueError("Retained command evidence differs")


def _check_index_binding(match, result, index):
    if not match or ("check_index" in result and index != int(match[1])):
        raise ValueError("Project QA check identity changed")


def _resolve_evidence_names(index, summary, result, expected):
    if type(index) is not int or index < 0:
        raise ValueError("Invalid project check index")
    stem = summary.stem + "-" + str(index)
    host_stem = stem
    argv = result.get("argv", [])
    if summary.stem == "protected_commands" and "--stems" in argv:
        pos = argv.index("--stems")
        stems = argv[pos + 1].split(",") if pos + 1 < len(argv) else []
        first = (index // 16) * 16
        expected = [summary.stem + "-" + str(i) for i in range(first, first + len(stems))]
        if not 1 <= len(stems) <= 16 or stems != expected or stem not in stems:
            raise ValueError("Project QA batch identity changed")
        host_stem = summary.stem + "-batch-" + str(first)
    return stem, host_stem, expected


def _verify_record_files(record, evidence, stem, files):
    for i, item in enumerate(record.get("generated_outputs", [])):
        artifact = Path(item["artifact"]).resolve(strict=True)
        if (
            artifact != evidence / (stem + ".generated-" + str(i))
            or artifact.stat().st_size != item["size"]
            or hashlib.sha256(artifact.read_bytes()).hexdigest() != item["sha256"]
        ):
            raise ValueError("Generated output evidence changed")
        files.append(artifact)


def _project_check_evidence(summary, cycle_dir, verified, expected=None):
    evidence = Path(cycle_dir).resolve(strict=True) / "evidence"
    summary = Path(summary).resolve(strict=True)
    if summary.parent != evidence or summary.name not in {"validation_commands.json", "test_commands.json", "protected_commands.json"}:
        raise ValueError("Invalid project QA summary")
    if summary in verified:
        prior = verified[summary]
        if expected is not None and prior[1] != expected:
            raise ValueError("Invalid retained check origin")
        return prior
    raw = summary.read_bytes()
    digest = hashlib.sha256(raw).hexdigest()
    if expected is not None and digest != expected:
        raise ValueError("Invalid retained check origin")
    document = json.loads(raw.decode("utf-8"))

    def retained(ref):
        prior = Path(ref["path"]).resolve(strict=True)
        prior_cycle = prior.parent.parent
        if (prior_cycle.parent != evidence.parent.parent or prior_cycle.name >= evidence.parent.name
                or prior.name != summary.name or not isinstance(ref.get("sha256"), str)):
            raise ValueError("Invalid retained check origin")
        old, _, files = _project_check_evidence(prior, prior_cycle, verified, ref["sha256"])
        return prior, old, files

    if "reused_from" in document:
        prior, old, files = retained(document["reused_from"])
        _verify_prior_record(old, document)
        verified[summary] = document, digest, [prior, *files]
        return verified[summary]
    files = []
    plan = None

    def verify_plan_hash(record, plan, index, result, document):
        if (
            record.get("plan_sha256") != plan_digest
            or plan.get("commands", {}).get(summary.stem + "-" + str(index)) != result.get("project_command")
            or record.get("log") != result.get("worker_log")
            or record.get("log_sha256") != result.get("worker_log_sha256")
            or record.get("candidate_calls", []) != result.get("candidate_calls", [])
            or record.get("command") != result.get("project_command")
            or record.get("task_id") != document.get("task_id")
            or record.get("candidate", {}).get("source_id") != document.get("source_id")
            or record.get("candidate", {}).get("tree_id") != document.get("tree_id")
        ):
            raise ValueError("Project QA worker identity changed")

    def collect_report():
        if (
            report != evidence / (stem + ".pytest.xml")
            or hashlib.sha256(report.read_bytes()).hexdigest() != record["pytest_report_sha256"]
            or pytest_report(report) != record["pytest_cases"]
        ):
            raise ValueError("Project pytest report changed")
        files.append(report)
        phase_path = Path(record.get("pytest_cases_report", "")).resolve(strict=True)
        if (
            phase_path != evidence / (stem + ".pytest-cases.json")
            or phase_path.stat().st_size > 8 * 1024 * 1024
            or hashlib.sha256(phase_path.read_bytes()).hexdigest() != record.get("pytest_cases_report_sha256")
            or pytest_outcomes(json.loads(phase_path.read_text(encoding="utf-8")), record["pytest_cases"])
            != record.get("pytest_test_outcomes")
        ):
            raise ValueError("Project pytest phase evidence changed")
        files.append(phase_path)

    for position, result in enumerate(document["results"]):
        if "reused_from" in result:
            _, old, prior_files = retained(result["reused_from"])
            files.extend(prior_files)
            index = result.get("check_index")
            _verify_original_command(old, index, result)
            continue
        # Sparse reproductions retain the original command index in the worker name.
        index = result.get("check_index", position)
        if "worker_record" in result:
            match = re.fullmatch(re.escape(summary.stem) + r"-(\d+)\.worker\.json",
                                 Path(result["worker_record"]).name)
            _check_index_binding(match, result, index)
            index = int(match[1])
        stem, host_stem, expected = _resolve_evidence_names(index, summary, result, expected)
        if result.get("host_stem", host_stem) != host_stem:
            raise ValueError("Project QA host identity changed")
        record = None
        for key, suffix in (("stdout", ".stdout.log"), ("stderr", ".stderr.log"),
                            ("worker_record", ".worker.json"), ("worker_log", ".worker.log")):
            if key not in result:
                continue
            path = Path(result[key]).resolve(strict=True)
            expected_stem = host_stem if key in ("stdout", "stderr") else stem
            if path != evidence / (expected_stem + suffix):
                raise ValueError("Project QA evidence changed")
            raw = path.read_bytes()
            if hashlib.sha256(raw).hexdigest() != result[key + "_sha256"]:
                raise ValueError("Project QA evidence changed")
            if key == "worker_record":
                record = json.loads(raw.decode("utf-8"))
            files.append(path)
        if "worker_record" in result:
            if plan is None:
                plan_bytes = (evidence / "project-qa-plan.json").read_bytes()
                plan_digest = hashlib.sha256(plan_bytes).hexdigest()
                plan = json.loads(plan_bytes)
            verify_plan_hash(record, plan, index, result, document)
            if record.get("pytest_report"):
                from local_observation import pytest_report, pytest_outcomes
                report = Path(record["pytest_report"]).resolve(strict=True)
                collect_report()
            _verify_record_files(record, evidence, stem, files)
        for i, call in enumerate(result.get("candidate_calls", [])):
            path = candidate_call_log(call, evidence / (stem + "-call-" + str(i) + ".worker.log"))
            if path is not None:
                files.append(path)
    verified[summary] = document, digest, list(dict.fromkeys(files))
    return verified[summary]


def previous_qa_evidence(path, run_root):
    path = Path(path).resolve(strict=True)
    cycle = path.parent.parent
    if (cycle.parent != run_root or not re.fullmatch(r"cycle-\d{6}-[0-9a-f]{8}", cycle.name)
            or path != cycle / "evidence/qa-decision.json"):
        raise ValueError("Invalid previous QA location")
    record = json.loads(path.read_text(encoding="utf-8"))
    if record.get("status") != "fail":
        raise ValueError("Previous QA is not a failure")
    files = []
    for name in ("validation_commands", "test_commands"):
        report = record["checks"][name]
        summary = cycle / "evidence" / (name + ".json")
        if (Path(report["evidence_path"]).resolve() != summary
                or hashlib.sha256(summary.read_bytes()).hexdigest() != report["sha256"]):
            raise ValueError("Previous QA evidence changed")
        results = json.loads(summary.read_text(encoding="utf-8"))["results"]
        if any("worker_record" in row or row.get("worker_error") for row in results):
            files.extend(project_check_evidence(summary, cycle))
        files.append(summary)
    return files


REFERENCE_FORMATS = {".md", ".json", ".txt", ".log"}
SENSITIVE_REFERENCE_PARTS = {".git", ".codex", "keys", "credentials", "evaluation"}
RESTRICTED_EVIDENCE_PARTS = {"policy", "worker-boundaries"}


def reference_boundary(config):
    """Resolve the same operator-owned reference roots for every engine."""
    bases = [Path(config[k]).resolve() for k in ("source_root", "agency_root") if config.get(k)]
    exact = {Path(config[k]).resolve() for k in ("goal_file", "lab_contract", "handoff_file",
                                               "tasks_file", "project_tasks_file") if config.get(k)}
    if config.get("_config_path"):
        bases.append(Path(config["_config_path"]).resolve().parent.parent)
    run_root = (Path(config["state_dir"]).resolve() / "runs") if config.get("state_dir") else None
    return bases, exact, run_root


def reference_location(path, boundary, cycle_dir):
    bases, exact, run_root = boundary
    direct = path in exact or any(path.is_relative_to(base) for base in bases)
    run_evidence = False
    if run_root and path.is_relative_to(run_root):
        parts = {part.lower() for part in path.relative_to(run_root).parts}
        run_evidence = "evidence" in parts and not parts & RESTRICTED_EVIDENCE_PARTS
    return direct, run_evidence, review_artifact(path, cycle_dir, run_root)


def _configure_model(config, preset):
    if config.get("mode") == "project" and config.get("protected_codex_permissions") is not True:
        raise ValueError("Project mode requires protected Codex permissions")
    selected = (
        agent_settings.validate_preset(
            dict(preset, reasoning_effort=preset.get("reasoning_effort") or "medium")
        )
        if preset is not None
        else agent_settings.select(config)
    )
    effort = preset.get("reasoning_effort") if preset is not None else selected["reasoning_effort"]
    model_args = ["--model", selected["model"]]
    if effort is not None:
        model_args += ["-c", "model_reasoning_effort=" + json.dumps(effort)]
    return model_args


def _collect_suite_paths(suite, profile, relative_file, root):
    for check in suite["checks"]:
        for test in check.get("expected_tests") or []:
            profile[str(relative_file(root, test.split("::")[0]))] = "read"


def _add_absolute_path(path, catalog, run_root, supplied):
    if path.is_absolute() and path.resolve() == catalog and catalog.is_file():
        originals = {
            (proof["summary"], proof["sha256"])
            for proof in json.loads(catalog.read_text(encoding="utf-8")).get("retained_proofs", [])
        }
        for value, digest in sorted(originals):
            original = Path(value).resolve(strict=True)
            if (
                not original.is_relative_to(run_root)
                or hashlib.sha256(original.read_bytes()).hexdigest() != digest
            ):
                raise ValueError("Retained QA evidence changed")
            supplied.extend([original, *project_check_evidence(original, original.parent.parent)])


def _check_path_name(path, cycle, run_root, supplied):
    if (
        path.is_absolute()
        and path.name == "qa-decision.json"
        and path.is_file()
        and path.resolve() != cycle / "evidence/qa-decision.json"
        and path.resolve().is_relative_to(run_root)
    ):
        supplied.extend(previous_qa_evidence(path, run_root))


def _collect_programs(supplied, cycle, config, cycle_dir):
    absolute = {Path(value).resolve() for value in supplied if Path(value).is_absolute()}
    for name in ("validation_commands.json", "test_commands.json", "protected_commands.json"):
        summary = cycle / "evidence" / name
        if summary in absolute and (
            config["mode"] == "project"
            or any(
                "worker_record" in c or c.get("worker_error")
                for c in json.loads(summary.read_text(encoding="utf-8"))["results"]
            )
        ):
            supplied.extend(project_check_evidence(summary, cycle_dir))


def _resolve_artifacts(run_root, path, run_evidence):
    native_artifact = bool(run_root and verified_native_file(path, run_root.parent))
    pytest_artifact = False
    if run_evidence and path.name.endswith(".pytest.xml"):
        record = path.with_name(path.name.removesuffix(".pytest.xml") + ".worker.json")
        if record.is_file():
            data = json.loads(record.read_text(encoding="utf-8"))
            pytest_artifact = (
                data.get("pytest_report") == str(path)
                and data.get("pytest_report_sha256") == hashlib.sha256(path.read_bytes()).hexdigest()
            )
    return native_artifact, pytest_artifact


def command(config, stage, *, writable=False, references=None, cycle_dir=None, preset=None):
    model_args = _configure_model(config, preset)
    if not config.get("protected_codex_permissions"):
        return config["codex"] + ["exec", "--json", "--sandbox",
            "workspace-write" if writable else "read-only"] + model_args
    # The legacy --sandbox flag overrides named permission profiles. Keep the
    # profile entirely in operator-controlled arguments and forbid escalation.
    profile = {":root": "deny", ":minimal": "read",
               ":workspace_roots": {".": "write" if writable else "read",
                                    ".git": "read", ".codex": "deny"}}
    if config.get("profile_version") == 2:
        from project_scope import canonical_scope
        workspace = profile[":workspace_roots"]
        if writable and config.get("_role_scope"):
            scope = canonical_scope(config["_role_scope"])
            if "." not in scope:
                workspace["."] = "read"
                for value in scope:
                    workspace[value.rstrip("/")] = "write"
        for value in config.get("_role_excluded", []):
            workspace[value.rstrip("/")] = "deny"
    for root in config.get("codex_read_roots", []):
        profile[str(Path(root).resolve(strict=True))] = "read"
    if config.get("_engineering_python"):
        root = Path(config["_engineering_python"]).parent
        profile[str(root / "Lib" / "site-packages")] = "deny"
    if not writable and config.get("protected_suite"):
        from inventory import verify_inventory
        suite = config["protected_suite"]
        root = verify_inventory(suite["root"], suite["manifest"], suite["sha256"])
        from inventory import relative_file
        _collect_suite_paths(suite, profile, relative_file, root)

    def include_reference():
        if (
            (path.suffix.lower() in REFERENCE_FORMATS or cycle_artifact or pytest_artifact)
            and (direct or run_evidence or cycle_artifact or native_artifact)
            and not {part.lower() for part in path.parts} & SENSITIVE_REFERENCE_PARTS
        ):
            profile[str(path)] = "read"

    if references is not None:
        pinned = [Path(p).resolve() for p in config.get("reference_roots", [])
                  if p in config.get("reference_revisions", {})]
        for root in pinned:
            profile[str(root)] = "read"
            profile[str(root / ".git")] = "deny"
        boundary = reference_boundary(config)
        run_root = boundary[2]
        supplied = list(references)
        if cycle_dir and run_root:
            cycle = Path(cycle_dir).resolve()
            catalog = cycle / "evidence/citation-index.json"
            for value in list(supplied):
                path = Path(value)
                _add_absolute_path(path, catalog, run_root, supplied)
                _check_path_name(path, cycle, run_root, supplied)
            _collect_programs(supplied, cycle, config, cycle_dir)
        for value in dict.fromkeys(supplied):
            path = Path(value)
            if not path.is_absolute() or not path.is_file():
                continue
            path = path.resolve()
            direct, run_evidence, cycle_artifact = reference_location(path, boundary, cycle_dir)
            native_artifact, pytest_artifact = _resolve_artifacts(run_root, path, run_evidence)
            include_reference()
    # TOML inline tables use '=' between keys and values.
    def toml_table(values):
        return "{" + ",".join(json.dumps(k) + "=" + (toml_table(v) if isinstance(v, dict)
                      else json.dumps(v)) for k, v in values.items()) + "}"
    inline = toml_table(profile)
    return [config["codex"][0], "-c", 'approval_policy="never"', "-c", "windows.sandbox=mxc",
            "-c", 'default_permissions="supervisor-role"',
            "-c", "permissions.supervisor-role.filesystem=" + inline,
            "-c", "permissions.supervisor-role.network.enabled=false",
            "--ask-for-approval", "never", "exec", "--ignore-user-config",
            "--ignore-rules", "--json"] + model_args
