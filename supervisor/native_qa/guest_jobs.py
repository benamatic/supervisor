"""Candidate-bound guest test definitions and coordinator-side observations."""
from pathlib import PurePosixPath

from . import contracts as c
from .build import relative


def command_valid(argv):
    """Validate the shared bounded command contract for jobs and probes."""
    return (isinstance(argv, list) and 1 <= len(argv) <= 64
            and all(isinstance(arg, str) and arg and len(arg) <= 8192 and "\0" not in arg for arg in argv))


def _validate_interactive_job(job, actions):
    if (
        job["mode"] != "interactive"
        or job.get("probe")
        or job["files"]
        or job["argv"]
        or not isinstance(actions, list)
        or not 1 <= len(actions) <= 24
        or sum(not isinstance(a, dict) or a.get("operation") != "assert" for a in actions) > 19
    ):
        raise ValueError("Invalid host visual job")


def _check_files(files):
    names = set()
    size = 0
    for item in files:
        if not isinstance(item, dict) or set(item) != {"path", "content"}:
            raise ValueError("Invalid guest test file")
        name = relative(item["path"])
        if PurePosixPath(name).as_posix() != name:
            raise ValueError("Guest test path must be canonical")
        if (
            name.casefold() in names
            or name == "."
            or name.split("/")[0].casefold().startswith("__sqa_")
            or not isinstance(item["content"], str)
        ):
            raise ValueError("Invalid guest test file")
        names.add(name.casefold())
        size += len(item["content"].encode())
    if size > 1024 * 1024:
        raise ValueError("Guest test source exceeds limit")


def _check_observation(obs):
    if (
        not isinstance(obs, dict)
        or set(obs) != {"stream", "operator", "expected"}
        or obs["stream"] not in ("stdout", "stderr", "exit_code")
        or obs["operator"] not in ("equal", "contains", "not_equal")
        or not isinstance(obs["expected"], str)
        or not obs["expected"]
    ):
        raise ValueError("Concrete guest observation required")
    if obs["stream"] == "exit_code" and (
        obs["operator"] == "contains" or not obs["expected"].lstrip("-").isdigit()
    ):
        raise ValueError("Invalid exit code observation")


def validate(job):
    if not isinstance(job, dict) or set(job) - {"probe", "visual_actions"} != {"files", "argv", "mode", "timeout", "observation"}:
        raise ValueError("Invalid guest test job")
    if type(job["timeout"]) is not int or not 1 <= job["timeout"] <= 300:
        raise ValueError("Invalid guest test execution budget")
    if job.get("visual_actions"):
        actions = job["visual_actions"]
        _validate_interactive_job(job, actions)
        for action in actions:
            c.action("windows", action)
            if action["operation"] not in ("click", "double_click", "right_click", "move", "scroll", "key", "drag", "type", "assert", "wait", "app_close") or (
                    action["operation"] == "assert" and action["selector"] != "screen"
                    and (action["selector"], action["operator"]) != ("screen:readout", "equal")):
                raise ValueError("Host visual jobs require visible text clicks and screen assertions")
        if actions[-1]["operation"] != "assert" or job["observation"]["stream"] != "stdout":
            raise ValueError("Host visual job requires a final screen assertion")
        obs = job["observation"]
        final = actions[-1]
        if obs != {"stream": "stdout", "operator": final["operator"], "expected": final["expected"]}:
            raise ValueError("Host visual observation differs from final assertion")
        return job
    files = job["files"]
    if not isinstance(files, list) or not 1 <= len(files) <= 32:
        raise ValueError("Guest test files required")
    _check_files(files)
    argv = job["argv"]
    if not command_valid(argv):
        raise ValueError("Invalid guest test command")
    if job["mode"] not in ("background", "interactive"):
        raise ValueError("Invalid guest test execution budget")
    obs = job["observation"]
    _check_observation(obs)
    if job.get("probe"):
        argv = job["probe"]
        if not command_valid(argv) or not any("{app}" in arg for arg in argv):
            raise ValueError("Independent probe must invoke the installed candidate")
    return job


def plan(platform, value):
    if isinstance(value, dict):
        if platform not in ("windows", "linux"):
            raise ValueError("Guest jobs require an owned desktop VM")
        return validate(value)
    return c.plan(platform, value)


def session_job(platform, job):
    """Keep Linux interactive session sockets alive across observer jobs in a lease."""
    validate(job)
    if job.get("visual_actions"):
        if platform not in ("windows", "linux"):
            raise ValueError("Host visual jobs require a desktop QEMU guest")
        return job
    if not job.get("probe"):
        raise ValueError("Product guest acceptance requires an isolated candidate probe")
    return job


def _invalid_receipt(receipt, job, observer):
    return (
        not isinstance(receipt, dict)
        or receipt.get("observer_isolation") != observer
        or receipt.get("job_sha256") != c.digest(job)
        or receipt.get("completed") is not True
        or receipt.get("exit_code") != 0
        or not isinstance(receipt.get("stdout"), str)
    )


def _invalid_action(row, action):
    return (
        not isinstance(row, dict)
        or row.get("action_sha256") != c.digest(action)
        or not isinstance(row.get("screenshot_sha256"), str)
        or not c.SHA.fullmatch(row["screenshot_sha256"])
    )


def _screenshot_mismatch(artifact, row, sha):
    return (
        artifact.name != row["screenshot_sha256"] + ".ppm"
        or not artifact.is_file()
        or artifact.stat().st_size > 64 * 1024 * 1024
        or sha(artifact) != row["screenshot_sha256"]
    )


def _inconsistent_actions(rows, actions, receipt):
    return (
        len(rows) != len(actions)
        or receipt["stdout"] != rows[-1].get("actual")
        or receipt.get("screenshot_sha256") != rows[-1].get("screenshot_sha256")
    )


def _has_receipt(receipt, job, restricted_job):
    return (
        isinstance(receipt, dict)
        and receipt.get("observer_isolation") == "readiness_only"
        and any(job == restricted_job(platform) for platform in ("windows", "linux"))
    )


def _diagnostic_receipt(purpose, receipt):
    return (
        purpose == "diagnostic"
        and isinstance(receipt, dict)
        and receipt.get("observer_isolation") == "diagnostic_only"
    )


def _missing_observation(receipt, readiness, diagnostic, job):
    return (
        not isinstance(receipt, dict)
        or (
            not readiness
            and not diagnostic
            and (receipt.get("observer_isolation") != "separate_principal" or not job.get("probe"))
        )
        or receipt.get("job_sha256") != c.digest(job)
        or receipt.get("completed") is not True
        or type(receipt.get("exit_code")) is not int
        or not isinstance(receipt.get("stdout"), str)
        or not isinstance(receipt.get("stderr"), str)
    )


def _command_mismatch(candidate, job):
    return (
        candidate.get("argv_sha256") != c.digest(job["probe"])
        or candidate.get("completed") is not True
        or type(candidate.get("exit_code")) is not int
        or not isinstance(candidate.get("stdout"), str)
        or not isinstance(candidate.get("stderr"), str)
    )


def measured(job, receipt, purpose="verification", *, observer="host_qmp"):
    """Recompute the verdict from authenticated runner observations."""
    validate(job)
    if job.get("visual_actions"):
        # The guest preview does not have QMP or legacy host-window isolation.
        if observer=="guest_sandbox":
            return None
        if (_invalid_receipt(receipt, job, observer)):
            return None
        rows = receipt.get("visual_results")
        actions = job["visual_actions"]
        if not isinstance(rows, list) or not 1 <= len(rows) <= len(actions):
            return None
        for index, (action, row) in enumerate(zip(actions, rows)):
            if (_invalid_action(row, action)):
                return None
            from pathlib import Path
            from .build import sha
            path = row.get("screenshot_path")
            if not isinstance(path, str):
                return None
            artifact = Path(path)
            if (_screenshot_mismatch(artifact, row, sha)):
                return None
            if action["operation"] != "assert":
                if row.get("passed") is not True:
                    return None
                continue
            actual, expected = row.get("actual"), action["expected"]
            if not isinstance(actual, str):
                return None
            passed = {"equal": actual == expected, "contains": expected in actual,
                      "not_equal": actual != expected}[action["operator"]]
            if row.get("passed") is not passed:
                return None
            if not passed:
                return False if index == len(rows) - 1 else None
        if (_inconsistent_actions(rows, actions, receipt)):
            return None
        return True
    from .setup import restricted_job
    readiness = (_has_receipt(receipt, job, restricted_job))
    diagnostic = (_diagnostic_receipt(purpose, receipt))
    if (_missing_observation(receipt, readiness, diagnostic, job)):
        return None
    # Older plans use a separate candidate probe. New jobs execute the reviewed
    # observer itself, which may drive a GUI, service, or other guest interface.
    probe = receipt
    if job.get("probe"):
        candidate = receipt.get("probe") or {}
        if (_command_mismatch(candidate, job)):
            return None
        if candidate["exit_code"] != 0 and job["observation"]["stream"] != "exit_code":
            return None
        if job["mode"] == "background":
            probe = candidate
    obs = job["observation"]
    actual = str(probe[obs["stream"]])
    expected = obs["expected"]
    verdict = {"equal": actual == expected, "contains": expected in actual,
               "not_equal": actual != expected}[obs["operator"]]
    if probe["exit_code"] != 0 and obs["stream"] != "exit_code":
        return None
    return verdict


def source_bundle(source, files, destination=None):
    """Transfer only the coordinator's verified candidate inventory."""
    import base64
    import hashlib
    import io
    from pathlib import Path
    import zipfile
    from .remote import MAX_ARTIFACT
    if source is None or files is None:
        return None
    root = Path(source).resolve(strict=True)
    buffer = destination if destination is not None else io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, expected in sorted(files.items()):
            relative(name)
            if expected is None:
                continue
            path = root / name
            if path.is_symlink() or not path.resolve(strict=True).is_relative_to(root) or not path.is_file():
                raise ValueError("Unsafe guest candidate source")
            digest = hashlib.sha256()
            with path.open("rb") as src, archive.open(name, "w") as output:
                for chunk in iter(lambda: src.read(1024 * 1024), b""):
                    digest.update(chunk)
                    output.write(chunk)
            if digest.hexdigest() != expected:
                raise ValueError("Guest candidate source changed: " + name)
    if destination is not None:
        from .build import sha
        if destination.stat().st_size > MAX_ARTIFACT:
            raise ValueError("Guest candidate source exceeds transfer limit")
        return {"source_path": str(destination), "sha256": sha(destination), "files": files}
    raw = buffer.getvalue()
    if len(raw) > MAX_ARTIFACT:
        raise ValueError("Guest candidate source exceeds transfer limit")
    return {"source": base64.b64encode(raw).decode(), "sha256": hashlib.sha256(raw).hexdigest(), "files": files}
