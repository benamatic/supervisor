"""Common local entry point for onboarding, preparation and project control."""
import argparse
from pathlib import Path
import runpy
import sys


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("serve", "operator-link", "status", "submit", "job", "clarify", "approve",
                                            "pause", "resume", "stop", "release-check", "qa-request", "resolve-blocker",
                                            "onboard", "prepare", "agency", "install", "migrate-v03", "sandbox-qa", "_worker"))
    parser.add_argument("arguments", nargs=argparse.REMAINDER)
    args = parser.parse_args()
    root = Path(__file__).resolve().parents[1]
    if args.command == "sandbox-qa":
        sys.path.insert(0, str(root))
        from supervisor.sandbox_qa import main as sandbox_main
        raise SystemExit(sandbox_main(args.arguments))
    if args.command == "migrate-v03":
        import subprocess
        raise SystemExit(subprocess.call([sys.executable, "-B", str(root / "tools/migrate_v03.py"), *args.arguments]))
    if args.command not in ("onboard", "prepare", "agency", "install"):
        sys.path.insert(0, str(root))
        from supervisor.local_service import main as service_main
        service_main(args.command, args.arguments)
        return
    entry = {"onboard": root / "tools/onboard.py", "prepare": root / "tools/prepare.py",
             "agency": root / "supervisor/agency.py", "install": root / "tools/install_supervisor.py"}[args.command]
    sys.path[:0] = [str(entry.parent), str(root / "supervisor")]
    sys.argv = [str(entry), *args.arguments]
    runpy.run_path(str(entry), run_name="__main__")


if __name__ == "__main__":
    main()
