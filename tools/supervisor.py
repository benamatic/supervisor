"""Common local entry point for onboarding, preparation and project control."""
import argparse
from pathlib import Path
import runpy
import sys


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("onboard", "prepare", "agency", "install"))
    parser.add_argument("arguments", nargs=argparse.REMAINDER)
    args = parser.parse_args()
    root = Path(__file__).resolve().parents[1]
    entry = {"onboard": root / "tools/onboard.py", "prepare": root / "tools/prepare.py",
             "agency": root / "supervisor/agency.py", "install": root / "tools/install_supervisor.py"}[args.command]
    sys.path[:0] = [str(entry.parent), str(root / "supervisor")]
    sys.argv = [str(entry), *args.arguments]
    runpy.run_path(str(entry), run_name="__main__")


if __name__ == "__main__":
    main()
