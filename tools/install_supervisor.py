"""Install or update a local, versioned Supervisor copy."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import tempfile
import time

ROOT = Path(__file__).resolve().parents[1]
MARKER = ".supervisor-install.json"
MANIFEST = ".supervisor-release.json"
LAUNCHER = '''"""Launch the currently installed Supervisor release."""
import json, re, runpy, sys
from pathlib import Path
root = Path(__file__).resolve().parent
sys.dont_write_bytecode = True
version = json.loads((root / ".supervisor-install.json").read_text())["current"]
if not re.fullmatch(r"[a-f0-9]{64}", version):
    raise SystemExit("Invalid Supervisor installation")
entry = root / "releases" / version / "tools" / "supervisor.py"
sys.path.insert(0, str(entry.parent))
sys.argv[0] = str(entry)
runpy.run_path(str(entry), run_name="__main__")
'''


def digest(path):
    h = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


def inventory(source, *, use_manifest=True):
    installed = source / MANIFEST
    if use_manifest and installed.is_file():
        return json.loads(installed.read_text(encoding="utf-8"))["files"]
    # The distribution layout also works for GitHub source archives. Keep the
    # public documentation list explicit so local handoffs never enter a package.
    public_docs = {"README.md", "LICENSE", "NOTICE.md", "AGENTS.md", "documentation/README.md",
                   "documentation/product-goals.md", "documentation/roadmap.md",
                   "documentation/implementation-status.md", "documentation/architecture.md",
                   "documentation/development.md", "documentation/getting-started.md",
                   "documentation/native-qa.md", "documentation/operations.md",
                   "documentation/technology-stack.md", "documentation/user-guide.md",
                   "docs/project-onboarding.md", "docs/native-qa.md", "mkdocs.yml",
                   "requirements-docs.txt", "requirements-native.txt", "RELEASE-NOTES.md"}
    public_docs.update({"documentation/core-continuity.md", "documentation/qa-execution-plan.md", "documentation/qa-testing-lab.md", "documentation/qa-toolset-status.md"})
    public_docs.update({"documentation/sprint-workflow.md", "documentation/infrastructure-042.md"})
    names = set(public_docs)
    public_tools = {"qa_disk_reader.py", "adoption.py", "install_supervisor.py", "supervisor.py", "onboard.py", "onboarding_plan.py",
                    "product_discovery.py", "prepare.py", "native_companion.py", "native_node.py", "native_setup.py",
                    "install_apple_node.py", "deploy_demo.py", "migrate_plan.py", "migrate_v03.py", "provision_runtime.py",
                    "build_linux_seed.py", "preprofile_binding.py", "bind_execution.py",
                    "native_static_smoke.py", "native_web_smoke.py", "native_recovery_media.py"}
    for directory in ("supervisor", "documentation/reference", "documentation/public"):
        base = source / directory
        if base.is_dir():
            names.update(p.relative_to(source).as_posix() for p in base.rglob("*") if p.is_file())
    names.update("tools/" + name for name in public_tools)
    result = {}
    for name in sorted(names):
        p = Path(name)
        if (any(part in ("tests", "__pycache__", ".git") for part in p.parts) or
                (name not in public_docs and p.name != ".dockerignore" and
                 p.suffix.lower() not in (".py", ".json", ".txt", ".ps1", ".sh", ".hcl", ".pkrtpl", ".md", ".html", ".css", ".js", ".browser"))):
            continue
        path = source / p
        if not path.is_file():
            continue
        if path.is_symlink() or not path.resolve().is_relative_to(source):
            raise ValueError("Linked release input: " + name)
        result[p.as_posix()] = digest(path)
    return result


def write_manifest(source):
    files = inventory(source, use_manifest=False)
    encoded = json.dumps(files, sort_keys=True, separators=(",", ":")).encode()
    version = hashlib.sha256(encoded).hexdigest()
    (source / MANIFEST).write_text(json.dumps({"version": version, "files": files}, indent=2) + "\n", encoding="utf-8", newline="\n")
    return version


def _verify_inventory(files):
    if not files or "tools/supervisor.py" not in files:
        raise ValueError("Incomplete Supervisor release")
    if any(
        not isinstance(n, str)
        or Path(n).is_absolute()
        or ".." in Path(n).parts
        or "\\" in n
        or ":" in n
        or not re.fullmatch(r"[a-f0-9]{64}", sha)
        for n, sha in files.items()
    ):
        raise ValueError("Invalid release inventory")


def _verify_release(release, present, files, version):
    if (
        release.is_symlink()
        or any(p.is_symlink() for p in release.rglob("*"))
        or present != set(files) | {MANIFEST}
        or not (release / MANIFEST).is_file()
        or json.loads((release / MANIFEST).read_text(encoding="utf-8"))
        != {"version": version, "files": files}
        or any(not (release / n).is_file() or digest(release / n) != sha for n, sha in files.items())
    ):
        raise ValueError("Existing release failed integrity verification")


def publish(source, destination):
    """Bound retries when Windows briefly holds a staged file or directory open."""
    for delay in (0.05, 0.1, 0.25, 0.5, 1, 2, 3, None):
        try:
            os.replace(source, destination)
            return
        except PermissionError as exc:
            if delay is None or getattr(exc, "winerror", None) not in (5, 32, 33):
                raise
            time.sleep(delay)


def install(source, prefix):
    source, prefix = source.resolve(strict=True), prefix.resolve()
    if prefix.is_relative_to(source) or source.is_relative_to(prefix):
        raise ValueError("Choose an installation prefix separate from the source")
    files = inventory(source)
    _verify_inventory(files)
    encoded = json.dumps(files, sort_keys=True, separators=(",", ":")).encode()
    version = hashlib.sha256(encoded).hexdigest()
    if (source / MANIFEST).is_file():
        declared = json.loads((source / MANIFEST).read_text(encoding="utf-8"))
        if declared.get("version") != version:
            raise ValueError("Release inventory identity mismatch")
    prefix.mkdir(parents=True, exist_ok=True)
    if any(prefix.iterdir()) and not (prefix / MARKER).is_file():
        raise ValueError("Installation prefix is not an owned Supervisor installation")
    lock = prefix / ".install-lock"
    lock.mkdir()
    try:
        releases = prefix / "releases"
        releases.mkdir(exist_ok=True)
        release = releases / version
        if release.exists():
            present = {p.relative_to(release).as_posix() for p in release.rglob("*") if p.is_file()}
            _verify_release(release, present, files, version)
        else:
            with tempfile.TemporaryDirectory(dir=releases) as temp:
                stage = Path(temp) / "release"
                stage.mkdir()
                for name, sha in files.items():
                    relative = Path(name)
                    src = source / relative
                    if (relative.is_absolute() or ".." in relative.parts or src.is_symlink()
                            or not src.resolve().is_relative_to(source) or digest(src) != sha):
                        raise ValueError("Release input changed: " + name)
                    dest = stage / relative
                    dest.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(src, dest)
                    if digest(dest) != sha:
                        raise ValueError("Release copy changed: " + name)
                (stage / MANIFEST).write_text(json.dumps({"version": version, "files": files}, indent=2),
                                               encoding="utf-8")
                publish(stage, release)
        launcher = prefix / "supervisor.py"
        if not launcher.exists():
            launcher.write_text(LAUNCHER, encoding="utf-8")
        elif launcher.read_text(encoding="utf-8") != LAUNCHER:
            raise ValueError("Installed launcher was modified")
        pointer = prefix / ".supervisor-install.tmp"
        pointer.write_text(json.dumps({"current": version}) + "\n", encoding="utf-8")
        publish(pointer, prefix / MARKER)
    finally:
        lock.rmdir()
    return version


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--prefix", type=Path)
    parser.add_argument("--write-manifest", action="store_true", help="Write the release inventory in the source directory")
    parser.add_argument("--source", type=Path, default=ROOT)
    args = parser.parse_args()
    if args.write_manifest:
        print("Release inventory", write_manifest(args.source.resolve(strict=True)))
    elif args.prefix:
        print("Installed Supervisor release", install(args.source, args.prefix))
    else:
        parser.error("--prefix is required for installation")


if __name__ == "__main__":
    import sys
    sys.path.insert(0, str(ROOT / "supervisor"))
    main()
