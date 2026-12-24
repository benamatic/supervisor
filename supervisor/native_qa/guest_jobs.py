"""Candidate-bound guest test definitions and coordinator-side observations."""
from . import contracts as c
from .build import relative


def validate(job):
    if not isinstance(job, dict) or set(job) - {"probe"} != {"files", "argv", "mode", "timeout", "observation"}:
        raise ValueError("Invalid guest test job")
    files = job["files"]
    if not isinstance(files, list) or not 1 <= len(files) <= 32:
        raise ValueError("Guest test files required")
    names = set()
    size = 0
    for item in files:
        if not isinstance(item, dict) or set(item) != {"path", "content"}:
            raise ValueError("Invalid guest test file")
        name = relative(item["path"])
        from pathlib import PurePosixPath
        if PurePosixPath(name).as_posix() != name:
            raise ValueError("Guest test path must be canonical")
        if name.casefold() in names or name == "." or name.split("/")[0].casefold().startswith("__sqa_") or not isinstance(item["content"], str):
            raise ValueError("Invalid guest test file")
        names.add(name.casefold())
        size += len(item["content"].encode())
    if size > 1024 * 1024:
        raise ValueError("Guest test source exceeds limit")
    argv = job["argv"]
    if not isinstance(argv, list) or not 1 <= len(argv) <= 64 or any(
            not isinstance(x, str) or not x or len(x) > 8192 or "\0" in x for x in argv):
        raise ValueError("Invalid guest test command")
    if job["mode"] not in ("background", "interactive") or type(job["timeout"]) is not int or not 1 <= job["timeout"] <= 300:
        raise ValueError("Invalid guest test execution budget")
    obs = job["observation"]
    if (not isinstance(obs, dict) or set(obs) != {"stream", "operator", "expected"}
            or obs["stream"] not in ("stdout", "stderr", "exit_code")
            or obs["operator"] not in ("equal", "contains", "not_equal")
            or not isinstance(obs["expected"], str) or not obs["expected"]):
        raise ValueError("Concrete guest observation required")
    if obs["stream"] == "exit_code" and (obs["operator"] == "contains" or not obs["expected"].lstrip("-").isdigit()):
        raise ValueError("Invalid exit code observation")
    if job.get("probe"):
        argv = job["probe"]
        if (not isinstance(argv, list) or not 1 <= len(argv) <= 64
                or any(not isinstance(v, str) or not v or "\0" in v or len(v) > 8192 for v in argv)
                or not any("{app}" in v for v in argv)):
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
    if platform != "linux" or job["mode"] != "interactive":
        return job
    name = "sqa_session.py"
    if any(f["path"].casefold() == name for f in job["files"]):
        raise ValueError("Guest job uses reserved session wrapper")
    wrapper = '''import os,stat,sys
from pathlib import Path
lease=Path(os.environ["SQA_APP_ROOT"]).parent.name
home=Path("/tmp") / ("sqa-home-"+lease)
home.mkdir(mode=0o700,exist_ok=True)
info=home.lstat()
if not stat.S_ISDIR(info.st_mode) or info.st_uid!=os.getuid() or info.st_mode & 0o077:
 raise RuntimeError("Unsafe guest session home")
env=dict(os.environ,HOME=str(home),XDG_CACHE_HOME=str(home/"cache"),
         XDG_CONFIG_HOME=str(home/"config"),XDG_DATA_HOME=str(home/"data"))
os.execvpe(sys.argv[1],sys.argv[1:],env)
'''
    return dict(job, files=[*job["files"], {"path": name, "content": wrapper}],
                argv=["{python}", "{job}/" + name, *job["argv"]])


def measured(job, receipt):
    """Recompute the verdict from authenticated runner observations."""
    validate(job)
    if (not isinstance(receipt, dict) or receipt.get("job_sha256") != c.digest(job)
            or receipt.get("completed") is not True or type(receipt.get("exit_code")) is not int
            or not isinstance(receipt.get("stdout"), str) or not isinstance(receipt.get("stderr"), str)):
        return None
    # Older plans use a separate candidate probe. New jobs execute the reviewed
    # observer itself, which may drive a GUI, service, or other guest interface.
    probe = receipt
    if job.get("probe"):
        probe = receipt.get("probe") or {}
        if (probe.get("argv_sha256") != c.digest(job["probe"]) or probe.get("completed") is not True
                or type(probe.get("exit_code")) is not int or not isinstance(probe.get("stdout"), str)
                or not isinstance(probe.get("stderr"), str)):
            return None
    obs = job["observation"]
    actual = str(probe[obs["stream"]])
    expected = obs["expected"]
    verdict = {"equal": actual == expected, "contains": expected in actual,
               "not_equal": actual != expected}[obs["operator"]]
    if probe["exit_code"] != 0 and obs["stream"] != "exit_code":
        return None
    return verdict


def source_bundle(source, files):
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
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, expected in sorted(files.items()):
            relative(name)
            if expected is None:
                continue
            path = root / name
            if path.is_symlink() or not path.resolve(strict=True).is_relative_to(root) or not path.is_file():
                raise ValueError("Unsafe guest candidate source")
            raw = path.read_bytes()
            if hashlib.sha256(raw).hexdigest() != expected:
                raise ValueError("Guest candidate source changed: " + name)
            archive.writestr(name, raw)
    raw = buffer.getvalue()
    if len(raw) > MAX_ARTIFACT:
        raise ValueError("Guest candidate source exceeds transfer limit")
    return {"source": base64.b64encode(raw).decode(), "sha256": hashlib.sha256(raw).hexdigest(), "files": files}
