"""Install the optional Apple Silicon companion as a user LaunchAgent."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import platform
import plistlib
import shutil
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "supervisor"))
from native_qa.setup import HERE, MANIFEST, download, unpack, run


def _resolve_node(root):
    node_root = root / "node"
    entry = MANIFEST["android"]["node_archives"]["macos"]
    if not node_root.exists():
        with tempfile.TemporaryDirectory(dir=root) as td:
            archive = Path(td) / entry["file"]
            download("https://nodejs.org/dist/v24.15.0/" + entry["file"], archive, "sha256", entry["sha256"])
            unpack(archive, Path(td) / "unpacked")
            (Path(td) / "unpacked").replace(node_root)
    node = next(p for p in node_root.rglob("node") if p.is_file())
    npm = next(node_root.rglob("npm-cli.js"))
    appium = root / "appium"
    appium.mkdir(exist_ok=True)
    for name in ("package.json", "package-lock.json"):
        shutil.copyfile(HERE / "appium" / name, appium / name)
    env = dict(os.environ, PATH=str(node.parent) + os.pathsep + os.environ.get("PATH", ""))
    env.pop("APPIUM_HOME", None)
    lock_hash = hashlib.sha256((appium / "package-lock.json").read_bytes()).hexdigest()
    marker_file = appium / ".lock-sha256"
    if not (
        marker_file.exists()
        and marker_file.read_text() == lock_hash
        and (appium / "node_modules/appium").is_dir()
    ):
        subprocess.run(
            [str(node), str(npm), "ci", "--ignore-scripts", "--no-audit", "--no-fund"],
            cwd=appium,
            env=env,
            check=True,
            timeout=1800,
        )
        marker_file.write_text(lock_hash)
    return node, appium


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("csr", "install", "repair", "uninstall"))
    parser.add_argument("--root", type=Path, default=Path.home() / ".supervisor" / "apple-node")
    parser.add_argument("--config", type=Path, help="Operator-approved node configuration")
    parser.add_argument("--name", help="DNS name for certificate request")
    parser.add_argument("--authorize", action="store_true")
    parser.add_argument("--accept-licenses", action="store_true")
    args = parser.parse_args()
    root = args.root.resolve()
    if platform.system() != "Darwin" or platform.machine().lower() not in ("arm64", "aarch64"):
        parser.error("Apple Silicon macOS is required")
    if not args.authorize or root in (Path.home().resolve(), Path("/")):
        parser.error("A dedicated root and --authorize are required")
    marker = root / ".supervisor-apple-node"
    agent = Path.home() / "Library/LaunchAgents/org.supervisor.native-qa.plist"
    if args.command == "uninstall":
        if not marker.is_file():
            parser.error("Not a managed installation")
        if agent.exists():
            subprocess.run(["launchctl", "bootout", f"gui/{os.getuid()}", str(agent)], check=False)
            agent.unlink()
        # Retain enrollment keys and evidence for explicit operator disposal.
        print("Companion stopped. Enrollment and evidence retained at", root)
        return
    if not marker.exists() and root.exists() and any(root.iterdir()):
        parser.error("Use an empty dedicated root")
    root.mkdir(parents=True, exist_ok=True)
    marker.write_text("Supervisor Apple node v1\n")
    if args.command == "csr":
        import re
        if not args.name or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9.-]{0,252}", args.name):
            parser.error("Provide a valid DNS name")
        key, csr = root / "node.key", root / "node.csr"
        if key.exists() or csr.exists():
            parser.error("Enrollment files already exist")
        old = os.umask(0o077)
        try:
            run(["openssl", "req", "-new", "-newkey", "rsa:3072", "-nodes", "-keyout", key,
                 "-out", csr, "-subj", "/CN=" + args.name, "-addext", "subjectAltName=DNS:" + args.name])
        finally:
            os.umask(old)
        print("Submit the CSR to the Supervisor operator CA for approval:", csr)
        return
    if not args.accept_licenses or not args.config:
        parser.error("Install requires --config and --accept-licenses")
    config = json.loads(args.config.read_text(encoding="utf-8"))
    if config.get("platform") != "ios":
        parser.error("An iOS node configuration is required")
    for key in ("ca", "cert", "key"):
        if not Path(config[key]).is_file():
            parser.error("Complete certificate enrollment first")
    run(["xcodebuild", "-version"])
    run(["xcodebuild", "-license", "check"])
    run(["xcrun", "simctl", "list", "runtimes", "-j"])
    node, appium = _resolve_node(root)
    config.update(node=str(node), appium_dir=str(appium), state_dir=str(root / "leases"))
    config_path = root / "node.json"
    config_path.write_text(json.dumps(config, indent=2), encoding="utf-8")
    config_path.chmod(0o600)
    plist = {"Label": "org.supervisor.native-qa", "ProgramArguments": [
        sys.executable, str(ROOT / "tools/native_node.py"), "--config", str(config_path)],
        "RunAtLoad": True, "KeepAlive": True,
        "StandardOutPath": str(root / "node.log"), "StandardErrorPath": str(root / "node-error.log")}
    agent.parent.mkdir(parents=True, exist_ok=True)
    agent.write_bytes(plistlib.dumps(plist))
    subprocess.run(["launchctl", "bootout", f"gui/{os.getuid()}", str(agent)], check=False, capture_output=True)
    run(["launchctl", "bootstrap", f"gui/{os.getuid()}", agent])
    print("Apple companion installed. Verify node health from Supervisor before enabling iOS checks.")


if __name__ == "__main__":
    main()
