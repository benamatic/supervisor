"""Coordinator-owned isolated candidate builds. Recipes are operator configuration."""
import hashlib
import json
from pathlib import Path, PurePosixPath
import re
import shutil
import subprocess
import tarfile
import tempfile
import time
import uuid

from . import contracts as c
from .web import IMAGE
from .locations import docker as docker_cli
from .locking import try_lock


def relative(name):
    if (not isinstance(name, str) or not name or "\\" in name or ":" in name
            or PurePosixPath(name).is_absolute() or ".." in PurePosixPath(name).parts):
        raise ValueError("Expected a relative build path")
    return name


def sha(path):
    h = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def docker(args, timeout=120):
    p = subprocess.run([docker_cli(), *map(str, args)], capture_output=True, text=True, timeout=timeout)
    if p.returncode:
        raise RuntimeError("Docker build operation failed: " + p.stderr[-1000:])
    return p.stdout.strip()


def copy_executable(artifact, container, temporary):
    archive = temporary / "artifact.tar"
    with tarfile.open(archive, "w") as tar:
        info = tarfile.TarInfo("candidate")
        info.size = artifact.stat().st_size
        info.mode = 0o755
        with artifact.open("rb") as stream:
            tar.addfile(info, stream)
    with archive.open("rb") as stream:
        result = subprocess.run([docker_cli(), "cp", "-", container + ":/app"], stdin=stream,
                                capture_output=True, timeout=120)
    if result.returncode:
        raise RuntimeError("Docker artifact copy failed")


def check_image(image):
    volumes = docker(["image", "inspect", "--format", "{{json .Config.Volumes}}", image])
    if json.loads(volumes):
        raise ValueError("Build images must not declare persistent volumes")


class Builds:
    def __init__(self, root):
        self.root = Path(root).resolve() / "native-qa" / "builds"

    def resolve(self, candidate, recipe, source=None, files=None, stop=lambda: False):
        c.candidate_identity(candidate)
        key = c.digest([candidate, recipe])
        if source is None:
            return self._resolve(key, candidate, recipe, source, files, stop)
        self.root.mkdir(parents=True, exist_ok=True)
        deadline = time.monotonic() + 650
        lock = None
        while not lock:
            if stop() or time.monotonic() >= deadline:
                raise RuntimeError("Native build lock wait cancelled or timed out")
            lock = try_lock(self.root / (key + ".lock"))
            if not lock:
                time.sleep(0.1)
        try:
            folder = self.root / key
            if folder.exists():
                try:
                    return self._resolve(key, candidate, recipe, None, files, stop)
                except (OSError, ValueError, KeyError, TypeError):
                    # Preserve an invalid or interrupted owned entry for inspection.
                    # Never replace a prior receipt or artifact in place.
                    if folder.is_symlink() or not folder.is_dir():
                        raise ValueError("Unsafe native build cache entry")
                    folder.rename(self.root / ("quarantine-" + key + "-" + uuid.uuid4().hex))
            return self._resolve(key, candidate, recipe, source, files, stop)
        finally:
            lock.close()

    @staticmethod
    def same_guest_build(left, right):
        """A desktop deployment template is independent of the guest build contract."""
        import copy
        if not left.get("guest_build") or not right.get("guest_build"):
            return False
        a, b = copy.deepcopy(left), copy.deepcopy(right)
        for item in (a, b):
            deployment = item.get("deployment", {})
            if deployment.get("kind") not in ("windows", "linux"):
                return False
            if not deployment.get("config", {}).pop("vm", None):
                return False
        return a == b

    def original_build_receipt(self, candidate, recipe, data):
        """Validate the retained original build behind a deployment-only reuse."""
        lineage = data["reused_from"]
        prior_key = c.sha(lineage["key"])
        prior = self.root / prior_key / "receipt.json"
        if sha(prior) != lineage["receipt_sha256"]:
            raise ValueError("Original native build receipt changed")
        original = json.loads(prior.read_text(encoding="utf-8"))
        if (original.get("reused_from") or original["key"] != prior_key
                or prior_key != c.digest([candidate, original["recipe"]])
                or original["candidate"] != candidate
                or original["inputs"] != data["inputs"] or original["sha256"] != data["sha256"]
                or not self.same_guest_build(original["recipe"], recipe)
                or sha(prior.parent / "artifact") != original["sha256"]):
            raise ValueError("Original guest build applicability differs")
        return original

    def reuse_guest_build(self, key, candidate, recipe, files, folder, stop):
        if not recipe.get("guest_build"):
            return None
        inputs = c.digest(files)
        for receipt in sorted(self.root.glob("*/receipt.json")):
            if stop():
                raise RuntimeError("Build cancelled")
            try:
                original = json.loads(receipt.read_text(encoding="utf-8"))
                if (original.get("reused_from") or original.get("candidate") != candidate
                        or original.get("inputs") != inputs
                        or original.get("key") != receipt.parent.name
                        or not self.same_guest_build(original["recipe"], recipe)):
                    continue
                data = dict(original, key=key, recipe=recipe,
                            reused_from={"key": original["key"], "receipt_sha256": sha(receipt)})
                self.original_build_receipt(candidate, recipe, data)
            except (OSError, ValueError, KeyError, TypeError):
                continue
            folder.mkdir(exist_ok=True)
            shutil.copyfile(receipt.parent / "artifact", folder / "artifact")
            if sha(folder / "artifact") != data["sha256"]:
                raise ValueError("Reused guest build artifact changed")
            pending = folder / "receipt.tmp"
            pending.write_text(json.dumps(data, sort_keys=True), encoding="utf-8")
            pending.replace(folder / "receipt.json")
            return self.config(data, folder)
        return None

    def _resolve(self, key, candidate, recipe, source, files, stop):
        folder = self.root / key
        receipt = folder / "receipt.json"

        def verify_cache(data, folder):
            if data.get("key") != key or data.get("candidate") != candidate or data.get("recipe") != recipe:
                raise ValueError("Native build receipt differs")
            if files is not None and data.get("inputs") != c.digest(files):
                raise ValueError("Native build receipt input inventory differs")
            if sha(folder / "artifact") != data["sha256"]:
                raise ValueError("Native build artifact changed")

        if receipt.is_file():
            data = json.loads(receipt.read_text(encoding="utf-8"))
            verify_cache(data, folder)
            if data.get("reused_from"):
                self.original_build_receipt(candidate, recipe, data)
            return self.config(data, folder)
        if source is None or files is None:
            raise ValueError("No trusted build for this candidate")
        reused = self.reuse_guest_build(key, candidate, recipe, files, folder, stop)
        if reused is not None:
            return reused

        def check_artifact(artifact, name):
            if (
                artifact.is_symlink()
                or not artifact.resolve().is_relative_to(Path(source).resolve())
                or not files.get(name)
                or sha(artifact) != files[name]
                or stop()
            ):
                raise ValueError("Delivered application package is unavailable or changed")

        if recipe.get("provider") == "delivered_package":
            name = relative(recipe["output"])
            artifact = Path(source) / name
            check_artifact(artifact, name)
            folder.mkdir(exist_ok=True)
            shutil.copyfile(artifact, folder / "artifact")
            if sha(folder / "artifact") != files[name]:
                raise ValueError("Application package changed during staging")
            data = {"key":key, "candidate":candidate, "recipe":recipe, "inputs":c.digest(files),
                    "sha256":files[name], "seconds":0}
            pending = folder / "receipt.tmp"
            pending.write_text(json.dumps(data, sort_keys=True), encoding="utf-8")
            pending.replace(receipt)
            return self.config(data, folder)
        if recipe.get("provider") == "static_web":
            return self.static_build(key, candidate, recipe, source, files, stop)
        remote = recipe.get("remote")
        guest = recipe.get("guest_build")

        def prepare_command():
            if not IMAGE.fullmatch(recipe["image"]):
                raise ValueError("Build toolchain image must be digest pinned")
            check_image(recipe["image"])
            command = recipe["command"]
            if (
                not isinstance(command, list)
                or not command
                or any(not isinstance(v, str) or not v for v in command)
            ):
                raise ValueError("Invalid approved build command")
            output = relative(recipe["output"])
            return command, output

        if not remote and not guest:
            command, output = prepare_command()
        self.root.mkdir(parents=True, exist_ok=True)
        started = time.monotonic()

        def verify_inputs(tree):
            for name, expected in files.items():
                relative(name)
                if expected is None:
                    continue
                src = Path(source) / name
                if src.is_symlink() or not src.resolve().is_relative_to(Path(source).resolve()):
                    raise ValueError("Unsafe candidate input")
                dest = tree / name
                dest.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(src, dest)
                if sha(dest) != expected:
                    raise ValueError("Candidate build input changed: " + name)

        def check_output(artifact_path, MAX_ARTIFACT, guest):
            if (
                not artifact_path.is_file()
                or artifact_path.stat().st_size > MAX_ARTIFACT
                or sha(artifact_path) != response["sha256"]
                or response["recipe_sha256"] != c.digest(guest["contract"])
                or response["files_sha256"] != c.digest(files)
            ):
                raise ValueError("Guest native build receipt differs")

        def verify_payload(artifact, MAX_ARTIFACT, response, remote):
            if (
                len(artifact) > MAX_ARTIFACT
                or hashlib.sha256(artifact).hexdigest() != response["sha256"]
                or response["recipe_sha256"] != c.digest(remote["contract"])
                or response["files_sha256"] != c.digest(files)
            ):
                raise ValueError("Remote native build receipt differs")

        def select_image(deploy, artifact, temp, image):
            if deploy.get("kind") == "web":
                runtime = deploy["runtime_image"]
                entrypoint = deploy["entrypoint"]
                if (
                    not IMAGE.fullmatch(runtime)
                    or not isinstance(entrypoint, list)
                    or not entrypoint
                    or any(not isinstance(v, str) or not v for v in entrypoint)
                ):
                    raise ValueError("Pinned runtime and approved entrypoint required")
                check_image(runtime)
                runtime_name = "sqa-image-" + uuid.uuid4().hex
                try:
                    docker(
                        [
                            "create",
                            "--pull",
                            "never",
                            "--name",
                            runtime_name,
                            "--network",
                            "none",
                            "--workdir",
                            "/app",
                            "--entrypoint",
                            entrypoint[0],
                            runtime,
                            *entrypoint[1:],
                        ]
                    )
                    copy_executable(artifact, runtime_name, temp)
                    image = docker(
                        [
                            "commit",
                            "--change",
                            "ENTRYPOINT " + json.dumps(entrypoint),
                            "--change",
                            "CMD []",
                            runtime_name,
                        ]
                    )
                finally:
                    try:
                        docker(["rm", "--force", runtime_name], timeout=30)
                    except (OSError, RuntimeError, subprocess.SubprocessError):
                        pass
                if not re.fullmatch(r"sha256:[0-9a-f]{64}", image):
                    raise ValueError("Invalid built image identity")
            return image

        with tempfile.TemporaryDirectory(dir=self.root) as temp:
            temp = Path(temp)
            tree = temp / "source"
            tree.mkdir()
            verify_inputs(tree)
            if stop():
                raise RuntimeError("Build cancelled")
            if guest:
                import base64
                from .mac_build import archive_source
                from .remote import MAX_ARTIFACT
                from .vm import BuildVM, backend_for
                from .manager import Manager
                from .setup import host
                platform = guest["platform"]
                if platform not in ("windows", "linux") or host() not in ("windows", "linux"):
                    raise ValueError("Native build requires a supported disposable desktop guest")
                provider = BuildVM(self.root.parent / "build-vms", platform, backend_for(guest["vm"]))
                manager = Manager(self.root.parent / "build-leases", {platform: provider}, 1, 8192)
                manager.recover()
                archive = temp / "source.zip"
                archive_source(tree, archive)
                lease = manager.acquire("build", platform, candidate, {"vm": guest["vm"],
                    "build_contract": {"name": guest["name"], "sha256": c.digest(guest["contract"]),
                                       "approved_contract": True}},
                                        guest.get("memory_mb", 4096), 1200)
                try:
                    response = provider.build(lease, {"name": c.identifier(guest["name"]), "candidate": candidate,
                        "recipe_sha256": c.digest(guest["contract"]), "approved_contract": guest["contract"],
                        "files": files,
                        "source_sha256": sha(archive), "source_path": str(archive),
                        "output_path": str(temp / "built-artifact")})
                finally:
                    manager.close(lease)
                artifact_path = temp / "built-artifact"
                check_output(artifact_path, MAX_ARTIFACT, guest)
                folder.mkdir(exist_ok=True)
                shutil.copyfile(artifact_path, folder / "artifact")
                data = {"key": key, "candidate": candidate, "recipe": recipe, "inputs": c.digest(files),
                        "sha256": response["sha256"], "image": None, "seconds": round(time.monotonic() - started, 3)}
                pending = folder / "receipt.tmp"
                pending.write_text(json.dumps(data, sort_keys=True), encoding="utf-8")
                pending.replace(receipt)
                return self.config(data, folder)
            if remote:
                import base64
                from .mac_build import archive_source
                from .remote import Node, MAX_ARTIFACT
                archive = temp / "source.zip"
                archive_source(tree, archive)
                raw = archive.read_bytes()
                response = Node(remote["endpoint"], "ios").request("build", {
                    "name": c.identifier(remote["name"]), "candidate": candidate,
                    "recipe_sha256": c.digest(remote["contract"]), "files": files,
                    "source_sha256": hashlib.sha256(raw).hexdigest(),
                    "source": base64.b64encode(raw).decode()}, timeout=650)
                artifact = base64.b64decode(response["artifact"], validate=True)
                verify_payload(artifact, MAX_ARTIFACT, response, remote)
                folder.mkdir(exist_ok=True)
                (folder / "artifact").write_bytes(artifact)
                data = {"key": key, "candidate": candidate, "recipe": recipe, "inputs": c.digest(files),
                        "sha256": response["sha256"], "image": None, "seconds": round(time.monotonic() - started, 3)}
                pending = folder / "receipt.tmp"
                pending.write_text(json.dumps(data, sort_keys=True), encoding="utf-8")
                pending.replace(receipt)
                return self.config(data, folder)
            name = "sqa-build-" + uuid.uuid4().hex
            try:
                docker(["create", "--pull", "never", "--name", name, "--network", "none", "--cap-drop", "ALL",
                        "--security-opt", "no-new-privileges", "--pids-limit", "256",
                        "--memory", str(recipe.get("memory_mb", 4096)) + "m",
                        "--workdir", "/work", "--entrypoint", command[0], recipe["image"], *command[1:]])
                docker(["cp", str(tree) + "/.", name + ":/work"])
                docker(["start", name])
                deadline = time.monotonic() + min(600, int(recipe.get("timeout", 300)))
                while docker(["inspect", "--format", "{{.State.Status}}", name]) == "running":
                    if stop() or time.monotonic() >= deadline:
                        raise RuntimeError("Candidate build cancelled or timed out")
                    time.sleep(0.2)
                if docker(["inspect", "--format", "{{.State.ExitCode}}", name]) != "0":
                    raise RuntimeError("Candidate build failed")
                docker(["cp", name + ":/work/" + output, temp / "artifact"])
                artifact = temp / "artifact"
                if artifact.is_symlink() or not artifact.is_file():
                    raise ValueError("Build output must be a regular file")
                image = None
                deploy = recipe["deployment"]
                image = select_image(deploy, artifact, temp, image)
                data = {"key": key, "candidate": candidate, "recipe": recipe,
                        "inputs": c.digest(files), "sha256": sha(artifact), "image": image,
                        "seconds": round(time.monotonic() - started, 3)}
                # Publish the receipt last. A partial build cannot authorize evidence.
                folder.mkdir(exist_ok=True)
                shutil.copyfile(artifact, folder / "artifact")
                pending = folder / "receipt.tmp"
                pending.write_text(json.dumps(data, sort_keys=True), encoding="utf-8")
                pending.replace(receipt)
            finally:
                try:
                    docker(["rm", "--force", name], timeout=30)
                except (OSError, RuntimeError, subprocess.SubprocessError):
                    pass
        return self.config(data, folder)

    def static_build(self, key, candidate, recipe, source, files, stop):
        """Package inventoried static assets without executing candidate code."""
        import zipfile
        if recipe["deployment"]["kind"] != "static_web" or not files:
            raise ValueError("Static web requires an inventoried asset bundle")
        toolchains = {"pyproject.toml", "requirements.txt", "go.mod", "pom.xml", "build.gradle",
                      "build.gradle.kts", "Cargo.toml", "vite.config.js", "vite.config.ts",
                      "webpack.config.js", "next.config.js", "next.config.mjs"}
        if any(Path(name).name in toolchains or name.endswith((".csproj", ".sln")) for name in files):
            raise ValueError("Static web cannot build this toolchain; approve an isolated runtime")
        if "package.json" in files and files["package.json"]:
            package = Path(source) / "package.json"
            if package.is_symlink() or sha(package) != files["package.json"]:
                raise ValueError("Candidate package manifest changed")
            manifest = json.loads(package.read_text(encoding="utf-8"))
            if (set(manifest.get("scripts", {})) & {"build", "start", "dev"}
                    or manifest.get("dependencies") or manifest.get("devDependencies")):
                raise ValueError("Web package requires an approved isolated build/runtime")
        allowed = {".html", ".css", ".js", ".json", ".svg", ".png", ".jpg", ".jpeg", ".gif",
                   ".webp", ".ico", ".woff", ".woff2", ".txt", ".map", ".wasm"}
        folder = self.root / key
        self.root.mkdir(parents=True, exist_ok=True)
        started = time.monotonic()
        with tempfile.TemporaryDirectory(dir=self.root) as temporary:
            artifact = Path(temporary) / "artifact"
            total = 0
            with zipfile.ZipFile(artifact, "w", zipfile.ZIP_DEFLATED) as archive:
                for name, expected in sorted(files.items()):
                    relative(name)
                    if expected is None:
                        continue
                    path = Path(source) / name
                    if path.suffix.lower() not in allowed:
                        continue
                    if (path.is_symlink() or not path.resolve().is_relative_to(Path(source).resolve())
                            or not path.is_file()):
                        raise ValueError("Unsupported static asset: " + name)
                    total += path.stat().st_size
                    if total > 64 * 1024 * 1024 or len(files) > 4096 or stop():
                        raise ValueError("Static asset budget exceeded or cancelled")
                    raw = path.read_bytes()
                    if hashlib.sha256(raw).hexdigest() != expected:
                        raise ValueError("Candidate build input changed: " + name)
                    info = zipfile.ZipInfo(name, (1980, 1, 1, 0, 0, 0))
                    info.compress_type = zipfile.ZIP_DEFLATED
                    archive.writestr(info, raw)
                if "index.html" not in archive.namelist():
                    raise ValueError("Static web requires index.html")
            folder.mkdir(exist_ok=True)
            shutil.copyfile(artifact, folder / "artifact")
            data = {"key": key, "candidate": candidate, "recipe": recipe, "inputs": c.digest(files),
                    "sha256": sha(folder / "artifact"), "image": None,
                    "seconds": round(time.monotonic() - started, 3)}
            pending = folder / "receipt.tmp"
            pending.write_text(json.dumps(data, sort_keys=True), encoding="utf-8")
            pending.replace(folder / "receipt.json")
        return self.config(data, folder)

    @staticmethod
    def config(data, folder):
        deploy = data["recipe"]["deployment"]
        common = {"candidate": data["candidate"], "build": data["key"], "artifact_sha256": data["sha256"]}
        if deploy["kind"] == "static_web":
            return dict(common, artifact={"path": str(folder / "artifact"), "sha256": data["sha256"]},
                        runtime=deploy["runtime"])
        if deploy["kind"] == "web":
            config = dict(common, services=dict(deploy.get("services", {}), **{deploy["target"]["service"]: data["image"]}),
                          browser_image=deploy["browser_image"], target=deploy["target"])
            if "persistent_data" in deploy:
                if type(deploy["persistent_data"]) is not bool:
                    raise ValueError("Invalid web data volume setting")
                config["persistent_data"] = deploy["persistent_data"]
            return config
        return dict(common, artifact={"path": str(folder / "artifact"), "sha256": data["sha256"]},
                    **deploy["config"])
