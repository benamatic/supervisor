"""Provision an operator-approved Windows Python installer into a new owned directory."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "supervisor"))
from inventory import sha, verify_plain_tree


def provision(installer, expected, prefix, native=False):
    if os.name != "nt":
        raise ValueError("Managed Python provisioning requires Windows")
    installer = installer.resolve(strict=True)
    if len(expected) != 64 or sha(installer) != expected.lower():
        raise ValueError("Installer SHA-256 does not match the operator-approved digest")
    prefix = prefix.resolve()
    if prefix.exists():
        raise ValueError("Choose a new owned runtime directory")
    prefix.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run([str(installer), "/quiet", "InstallAllUsers=0", "Include_launcher=0", "Include_test=0",
                    "Include_pip=1", "PrependPath=0", "AssociateFiles=0", "Shortcuts=0",
                    "TargetDir=" + str(prefix)], check=True, timeout=900)
    verify_plain_tree(prefix)
    python = prefix / "python.exe"
    if not python.is_file() or not (prefix / "Lib/encodings").is_dir():
        raise ValueError("Installer did not provide a full Python runtime")
    subprocess.run([str(python), "-I", "-c", "import sys, pip; assert sys.version_info >= (3, 11)"],
                   check=True, timeout=30)
    if native:
        requirements = ROOT / "requirements-native.txt"
        subprocess.run([str(python), "-I", "-m", "pip", "install", "--only-binary=:all:",
                        "--require-hashes", "-r", str(requirements)], check=True, timeout=900)
        subprocess.run([str(python), "-I", "-c",
                        "import cryptography; assert cryptography.__version__ == '51.0.1'"],
                       check=True, timeout=30)
        verify_plain_tree(prefix)
    files = {p.relative_to(prefix).as_posix(): sha(p) for p in sorted(prefix.rglob("*")) if p.is_file()}
    manifest = prefix.with_name(prefix.name + ".manifest.json")
    manifest.write_text(json.dumps({"installer_sha256": expected.lower(), "files": files}, indent=2) + "\n",
                        encoding="utf-8")
    return prefix


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--installer", type=Path, required=True)
    parser.add_argument("--sha256", required=True)
    parser.add_argument("--prefix", type=Path, required=True)
    parser.add_argument("--native", action="store_true", help="Install pinned native verification dependencies before sealing")
    args = parser.parse_args()
    print(provision(args.installer, args.sha256, args.prefix, args.native))
