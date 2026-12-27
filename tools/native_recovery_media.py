"""Stage a pinned recovery ISO for an existing Supervisor native QA manager."""
import argparse
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "supervisor"))
from native_qa.media import stage

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("--manager-root", required=True, type=Path)
parser.add_argument("--iso", required=True, type=Path)
parser.add_argument("--sha256", required=True)
parser.add_argument("--authorize", action="store_true")
args = parser.parse_args()
if not args.authorize:
    parser.error("Explicit authorization is required to stage recovery media")
print(json.dumps(stage(args.manager_root, args.iso, args.sha256), indent=2))
