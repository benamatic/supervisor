"""Historical v0.3.x plan reader; active migration is handled by v2 review."""
import argparse
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "supervisor"))
import agency
import approved_plan


validate_remaining_split = approved_plan.validate_remaining_split


def retain_intake(previous_directory, directory):
    """Carry immutable reference evidence into a separately reviewed revision."""
    previous_directory, directory = Path(previous_directory), Path(directory)
    if previous_directory.resolve() == directory.resolve():
        return
    state_path = previous_directory / "onboarding.json"
    evidence_path = previous_directory / "intake-evidence.json"
    if not state_path.is_file() or not evidence_path.is_file():
        raise ValueError("Original onboarding reference evidence is unavailable")
    state = agency.load_json(state_path)
    if not state.get("intake_evidence_sha256") or agency.sha_file(evidence_path) != state["intake_evidence_sha256"]:
        raise ValueError("Original onboarding reference evidence changed")
    directory.mkdir(parents=True, exist_ok=True)
    for name in ("intake-evidence.json", "onboarding.json"):
        source, destination = previous_directory / name, directory / name
        if destination.exists():
            if name == "intake-evidence.json" and agency.sha_file(destination) != state["intake_evidence_sha256"]:
                raise ValueError("Revision contains different intake evidence")
            if name == "onboarding.json" and agency.load_json(destination).get("intake_evidence_sha256") != state["intake_evidence_sha256"]:
                raise ValueError("Revision contains a different onboarding identity")
        else:
            with destination.open("xb") as stream:
                stream.write(source.read_bytes())


def migrate(profile, workspace, fingerprint, allow_assertion_revision=False, split_remaining=None, native_policy=None):
    raise ValueError(
        "Legacy plan migration requires its compatible pinned Supervisor v0.3.x release. "
        "For v2, use a reviewed new contract; use migrate-v03 inspect for an explicit legacy conversion."
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.error(
        "Legacy plan migration requires its compatible pinned v0.3.x release; "
        "use reviewed v2 contract or migrate-v03 inspect"
    )
