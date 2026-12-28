"""Prepare an operator-owned project profile and pin a separately provisioned runtime."""
import argparse
import json
from pathlib import Path
import shutil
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


def npm_overlay(spec, workspace, source, toolchains):
    """Prepare a locked npm tree using an explicitly authorized offline cache."""
    if not spec:
        return None
    relative = spec.get("directory", ".")
    relative_path(relative)
    project = (source / relative).resolve(strict=True)
    if not project.is_relative_to(source.resolve()):
        raise ValueError("npm project escapes source")
    hashes = {}
    target = workspace / "npm-dependencies"
    target.mkdir()
    for name in ("package.json", "package-lock.json"):
        path = project / name
        if not path.is_file() or sha(path) != spec.get(name + "_sha256"):
            raise ValueError("Provide an authorized matching npm manifest and lock: " + name)
        hashes[name] = sha(path)
        shutil.copy2(path, target / name)
    cache = Path(spec["cache"]).resolve(strict=True)
    from inventory import verify_inventory
    verify_inventory(cache, spec["cache_manifest"], spec["cache_sha256"])
    node = Path(spec["node"]).resolve(strict=True)
    cli = Path(spec["npm_cli"]).resolve(strict=True)
    if not all(any(p.is_relative_to(Path(t["root"])) for t in toolchains) for p in (node, cli)):
        raise ValueError("npm preparation requires pinned Node and npm toolchain files")
    # npm may write cache metadata, so use a private copy of the authorized cache.
    local_cache = workspace / "npm-cache"
    shutil.copytree(cache, local_cache)
    subprocess.run([str(node), str(cli), "ci", "--offline", "--ignore-scripts", "--no-audit", "--no-fund",
                    "--cache", str(local_cache)], cwd=target, check=True, timeout=600)
    verify_inventory(cache, spec["cache_manifest"], spec["cache_sha256"])
    from inventory import verify_plain_tree
    verify_plain_tree(target)
    entries = {p.relative_to(target).as_posix(): sha(p) for p in sorted(target.rglob("*")) if p.is_file()}
    manifest = workspace / "npm-dependencies.json"
    manifest.write_text(json.dumps(entries, indent=2) + "\n", encoding="utf-8")
    return {"path": str(target), "manifest": str(manifest), "sha256": sha(manifest),
            "directory": relative, "inputs": hashes}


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


def command_array(value):
    command = json.loads(value)
    if not isinstance(command, list) or not command or not all(isinstance(x, str) and x for x in command):
        raise argparse.ArgumentTypeError("Expected a nonempty JSON array of strings")
    return command


def migrate_profile(args):
    """Create a sibling profile without changing the old profile or state."""
    import agency
    import project_runner
    from inventory import verify_inventory
    old = args.profile.resolve(strict=True)
    new = args.output.resolve()
    if new.parent != old.parent or new.exists():
        raise ValueError("Use a new sibling profile to retain existing relative paths")
    config = json.loads(old.read_text(encoding="utf-8-sig"))
    if config.get("mode") != "project":
        raise ValueError("Only existing project profiles need this migration")
    source = (old.parent / config["source_root"]).resolve(strict=True)
    state = (old.parent / config["state_dir"]).resolve()
    suite = args.protected_suite.resolve(strict=True)
    manifest = new.with_suffix(".suite-manifest.json")
    if any(path.is_relative_to(boundary) or boundary.is_relative_to(path)
           for path in (new, manifest, suite) for boundary in (source, state / "runs")):
        raise ValueError("Keep the migration profile, suite and manifest outside worker-writable paths")
    checks = json.loads(args.protected_checks.read_text(encoding="utf-8-sig"))
    if not checks or any(not check.get("expected_tests") for check in checks):
        raise ValueError("Provide explicit expected_tests for each protected check")
    verify_plain_tree(suite)
    files = {path.relative_to(suite).as_posix(): sha(path) for path in suite.rglob("*") if path.is_file()}
    if not files:
        raise ValueError("Protected suite is empty")
    with manifest.open("x", encoding="utf-8") as stream:
        json.dump(files, stream, indent=2)
    created = False
    try:
        config.update(workflow="routed", protected_suite={"root": str(suite), "manifest": str(manifest),
                      "sha256": sha(manifest), "checks": checks})
        with new.open("x", encoding="utf-8") as stream:
            created = True
            json.dump(config, stream, indent=2)
        project_runner.runtime(agency.config_from(new))
        verify_inventory(suite, manifest, sha(manifest))
    except BaseException:
        if created:
            new.unlink()
        manifest.unlink()
        raise
    print(new)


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
