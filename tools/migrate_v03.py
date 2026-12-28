"""Inspect and explicitly transfer a quiescent v0.3.13 project to independent v2 control."""
import argparse
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from supervisor import migrate_v03


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("operation", choices=("inspect", "migrate", "validate", "rollback"))
    parser.add_argument("--legacy-release", type=Path, required=True)
    parser.add_argument("--profile", type=Path)
    parser.add_argument("--destination", type=Path, required=True)
    parser.add_argument("--approve")
    parser.add_argument("--legacy-native-index", type=Path)
    parser.add_argument("--transfer-ownership", action="store_true")
    parser.add_argument("--legacy-service-stopped", action="store_true")
    parser.add_argument("--acknowledge-ownership-return", action="store_true")
    args = parser.parse_args(argv)
    if args.operation != "validate" and not args.profile:
        parser.error("--profile is required")
    if args.operation in ("migrate", "rollback") and not args.approve:
        parser.error("--approve is required")
    legacy = migrate_v03.verify_release(args.legacy_release)
    sys.path.insert(0, str(legacy / "supervisor"))
    import agency
    if Path(agency.__file__).resolve() != legacy / "supervisor" / "agency.py":
        raise ValueError("Legacy verifier must run from the pinned release")
    if args.operation == "inspect":
        report = migrate_v03.inspect(args.profile, args.destination, agency, native_index=args.legacy_native_index)
        result = {key: report[key] for key in ("status", "contract_sha256", "review_sha256", "destination")}
    elif args.operation == "migrate":
        result = migrate_v03.migrate(args.profile, args.destination, args.approve, agency,
                                     transfer_ownership=args.transfer_ownership,
                                     legacy_service_stopped=args.legacy_service_stopped)
    elif args.operation == "rollback":
        result = migrate_v03.rollback(args.profile, args.destination, args.approve, agency,
                                      acknowledge_ownership=args.acknowledge_ownership_return)
    else:
        result = migrate_v03.validate(args.destination, agency)
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
