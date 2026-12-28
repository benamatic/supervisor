"""Optional Xcode builder on an enrolled Mac with an operator-pinned sandbox profile."""
import base64
import hashlib
import json
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import zipfile

from . import contracts as c
from .build import relative, sha
from .remote import MAX_ARTIFACT


def archive_source(tree, destination):
    with zipfile.ZipFile(destination, "w", zipfile.ZIP_DEFLATED) as archive:
        for path in sorted(tree.rglob("*")):
            if path.is_file():
                archive.write(path, path.relative_to(tree).as_posix())
    if destination.stat().st_size > MAX_ARTIFACT:
        raise ValueError("Native build source exceeds transfer limit")


def _unpack_build(io, raw, source):
    with zipfile.ZipFile(io.BytesIO(raw)) as archive:
        total = 0
        for entry in archive.infolist():
            relative(entry.filename)
            total += entry.file_size
            if total > 1024 * 1024 * 1024 or (entry.external_attr >> 16) & 0o170000 == 0o120000:
                raise ValueError("Unsafe Mac build archive")
            target = source / entry.filename
            if not target.resolve().is_relative_to(source):
                raise ValueError("Unsafe Mac build path")
            if entry.is_dir():
                target.mkdir(parents=True, exist_ok=True)
            else:
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(archive.read(entry))
                target.chmod(0o755 if (entry.external_attr >> 16) & 0o111 else 0o644)


def build(config, request):
    if sys.platform != "darwin":
        raise ValueError("Xcode builds require an enrolled Mac")
    name = c.identifier(request["name"])
    recipe = config["builds"][name]
    if c.digest(recipe) != request["recipe_sha256"]:
        raise ValueError("Mac build recipe differs from approved configuration")
    c.candidate_identity(request["candidate"])
    profile = Path(config["build_sandbox_profile"]).resolve(strict=True)
    if sha(profile) != c.sha(recipe["sandbox_sha256"]):
        raise ValueError("Mac build sandbox profile changed")
    raw = base64.b64decode(request["source"], validate=True)
    if len(raw) > MAX_ARTIFACT or hashlib.sha256(raw).hexdigest() != request["source_sha256"]:
        raise ValueError("Mac build source integrity failed")
    with tempfile.TemporaryDirectory(dir="/private/tmp", prefix="sqa-build-") as temp:
        work = Path(temp)
        source = work / "source"
        source.mkdir()
        import io
        _unpack_build(io, raw, source)
        expected = request["files"]
        actual = {p.relative_to(source).as_posix(): sha(p) for p in source.rglob("*") if p.is_file()}
        if actual != {k: v for k, v in expected.items() if v is not None}:
            raise ValueError("Mac build inventory differs")
        home = work / "home"
        home.mkdir()
        sandbox = work / "profile.sb"
        text = profile.read_text(encoding="utf-8")
        if "@WORKSPACE@" not in text:
            raise ValueError("Sandbox profile must restrict writes to @WORKSPACE@")
        sandbox.write_text(text.replace("@WORKSPACE@", json.dumps(str(work))), encoding="utf-8")
        env = {"HOME": str(home), "TMPDIR": str(work), "PATH": "/usr/bin:/bin:/usr/sbin:/sbin"}
        if config.get("developer_dir"):
            env["DEVELOPER_DIR"] = config["developer_dir"]
        version = subprocess.run(["/usr/bin/xcodebuild", "-version"], env=env, capture_output=True,
                                 text=True, check=True, timeout=20).stdout.strip()
        if version != recipe["toolchain"]:
            raise ValueError("Xcode version differs from approved build toolchain")
        # Check the operator's sandbox against a private sentinel and a listening socket.
        sentinel = Path(config["build_sentinel"]).resolve(strict=True)
        with socket.socket() as listener:
            listener.bind(("127.0.0.1", 0))
            listener.listen(1)
            probe = """import socket, sys
tests = [lambda: open(sys.argv[1], 'rb'), lambda: open(sys.argv[1], 'ab'),
         lambda: socket.create_connection(('127.0.0.1', int(sys.argv[2])), 1)]
for test in tests:
    try:
        test()
    except OSError:
        continue
    else:
        sys.exit(1)
"""
            subprocess.run(["/usr/bin/sandbox-exec", "-f", str(sandbox), sys.executable, "-c", probe,
                            str(sentinel), str(listener.getsockname()[1])], env=env, cwd=source,
                           capture_output=True, check=True, timeout=10)
        command = recipe["command"]
        if not isinstance(command, list) or not command:
            raise ValueError("Invalid approved Mac build command")
        command = [x.replace("@WORKSPACE@", str(work)) for x in command]
        subprocess.run(["/usr/bin/sandbox-exec", "-f", str(sandbox), *command], cwd=source,
                       env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=True,
                       timeout=min(600, int(recipe.get("timeout", 300))))
        output = (source / relative(recipe["output"])).resolve(strict=True)
        if not output.is_relative_to(work) or not output.is_file() or output.stat().st_size > MAX_ARTIFACT:
            raise ValueError("Invalid Mac build output")
        artifact = output.read_bytes()
        return {"artifact": base64.b64encode(artifact).decode(), "sha256": hashlib.sha256(artifact).hexdigest(),
                "recipe_sha256": c.digest(recipe), "files_sha256": c.digest(expected)}
