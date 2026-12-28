"""Prepare an operator-owned project profile and pin a separately provisioned runtime."""
import argparse
import json
from pathlib import Path
import re
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "supervisor"))
from inventory import sha, verify_plain_tree
from project_scope import relative_path


def python_overlay(spec, workspace, runtime):
    """Install explicitly authorized, hash-locked wheels into a new owned directory."""
    if not spec:
        return None
    lock = Path(spec["lock"]).resolve(strict=True)
    if sha(lock) != spec.get("sha256"):
        raise ValueError("Python dependency lock differs from the authorized digest")
    # Accept only pinned distributions and hashes. Reject pip options, URLs,
    # editable installs and nested requirement files.
    text = lock.read_text(encoding="utf-8-sig").replace("\\\n", " ").replace("\\\r\n", " ")
    pattern = r"[A-Za-z0-9][A-Za-z0-9_.-]*==[A-Za-z0-9][A-Za-z0-9_.+!-]*(?:\s+--hash=sha256:[0-9a-fA-F]{64})+"
    rows = [line.strip() for line in text.splitlines() if line.strip() and not line.lstrip().startswith("#")]
    if not rows or any(not re.fullmatch(pattern, row) for row in rows):
        raise ValueError("Python dependencies require exact versions and SHA256 wheel hashes")
    if not (runtime / "python.exe").is_file():
        raise ValueError("Provision the pinned Python runtime with pip to install dependencies")
    wheelhouse = Path(spec["wheelhouse"]).resolve(strict=True) if spec.get("wheelhouse") else None
    if wheelhouse is None and spec.get("allow_network") is not True:
        raise ValueError("Supply an authorized wheelhouse or explicitly allow dependency downloads")
    target = workspace / "python-dependencies"
    target.mkdir()
    # Install the verified bytes, never a mutable external requirements file.
    frozen = workspace / "python-dependency-lock.txt"
    frozen.write_text(text, encoding="utf-8")
    argv = [str(runtime / "python.exe"), "-I", "-m", "pip", "--isolated", "--disable-pip-version-check",
            "install", "--no-input", "--no-deps", "--only-binary=:all:", "--require-hashes", "--no-compile",
            "--target", str(target), "-r", str(frozen)]
    if wheelhouse:
        argv += ["--no-index", "--find-links", str(wheelhouse)]
    subprocess.run(argv, check=True, timeout=600)
    verify_plain_tree(target)
    manifest = workspace / "python-dependencies.json"
    entries = {p.relative_to(target).as_posix(): sha(p) for p in sorted(target.rglob("*")) if p.is_file()}
    if not entries:
        raise ValueError("Python dependency installation produced no files")
    manifest.write_text(json.dumps(entries, indent=2) + "\n", encoding="utf-8")
    return {"path": str(target), "manifest": str(manifest), "sha256": sha(manifest)}


def locked_dependencies(specs, source):
    """Bind operator-approved offline caches and exact project lock inputs."""
    from inventory import verify_inventory
    result = []
    required = {"cargo": ("Cargo.toml", "Cargo.lock"),
                "dotnet": ("packages.lock.json",),
                "gradle": ("gradle/verification-metadata.xml", "gradle/wrapper/gradle-wrapper.properties")}
    for spec in specs:
        kind, directory = spec["kind"], spec["directory"]
        if kind not in required:
            raise ValueError("Invalid locked dependency contract")
        relative_path(directory)
        root = (source / directory).resolve(strict=True)
        if not root.is_relative_to(source):
            raise ValueError("Dependency project escapes source")
        inputs = spec["inputs"]
        if not set(required[kind]) <= set(inputs):
            raise ValueError("Dependency contract lacks required lock inputs: " + kind)
        for name, expected in inputs.items():
            path = (root / name).resolve(strict=True)
            if not path.is_relative_to(root) or sha(path) != expected:
                raise ValueError("Dependency input changed: " + name)
        verify_inventory(spec["cache"], spec["cache_manifest"], spec["cache_sha256"])
        result.append(spec)
    return result


def main():
    """Legacy preparation remains available from its exact compatible release."""
    parser = argparse.ArgumentParser(description="The v0.4.0 project intake uses an explicitly reviewed contract.")
    parser.add_argument("kind", nargs="?", choices=("demo", "project", "migrate-profile"))
    parser.add_argument("arguments", nargs=argparse.REMAINDER)
    parser.parse_args()
    parser.error("Legacy preparation requires its compatible pinned v0.3.x release. "
                 "Use tools/onboard.py --objective for universal intake, or tools/supervisor.py "
                 "migrate-v03 inspect for explicitly reviewed conversion.")


if __name__ == "__main__":
    main()
