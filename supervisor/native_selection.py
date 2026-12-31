"""Resolve the committed native selection without mutating onboarding history."""
import hashlib
import json
import os
from pathlib import Path
import re


def profile_registration():
    """Local operator enrollment, scoped to one checkout and OS identity."""
    checkout = os.path.normcase(str(Path(__file__).resolve().parents[1]))
    key = hashlib.sha256(checkout.encode("utf-8")).hexdigest()
    return Path(os.environ["LOCALAPPDATA"]) / "Supervisor" / "qa-profiles" / key / "windows.json"


def enrolled_profiles():
    if not os.environ.get("LOCALAPPDATA"):
        return None
    path = profile_registration()
    if not path.is_file():
        return None
    record = json.loads(path.read_text(encoding="utf-8"))
    if (not isinstance(record, dict) or set(record) != {"root", "parent", "template"}
            or not isinstance(record["root"], str) or not Path(record["root"]).is_absolute()
            or any(not isinstance(record[k], str) or not re.fullmatch("[a-f0-9]{64}", record[k])
                   for k in ("parent", "template"))):
        raise ValueError("Invalid two-account Windows enrollment")
    return record


def window_launch(text):
    """Recognize desktop launch effects without consuming console checks."""
    text = " ".join(text.lower().split())
    return bool(re.search(r"\b(?:launch\w*|start(?:s|ing|up)?|run(?:s|ning)?|opens?|shows?|displays?)\b", text)
                and re.search(r"\b(?:window|gui|graphical interface|desktop interface|desktop application)\b", text)
                and not re.search(r"\b(?:stdout|stderr|standard (?:output|error)|(?:exit|return) (?:status|code)|"
                                  r"prints?|console output|headless|without (?:a |any )?window)\b", text))


def account_switches(text):
    """Lower bound from explicit ordered account visits, not a prediction of results."""
    if not re.search(r"\b(?:users?|accounts?|profiles?)\b", text, re.I):
        return 0
    path = []
    references = re.compile(
        r"\b(?i:user|account|profile|as|to)\s+([AB])\b"
        r"|\b(?i:(one|first|second)(?:\s+(?:fresh|local|windows|standard|os)){0,3}\s+(?:user|account|profile))\b")
    # "Reopen as A and B" expresses two visits, including the final session.
    text = re.sub(r"\b((?i:as|user|account|profile)\s+[AB])\s+(?i:and)\s+([AB])\b",
                  r"\1 and as \2", text)
    for letter, ordinal in references.findall(text):
        name = letter or ("B" if ordinal.lower() == "second" else "A")
        if not path or name != path[-1]:
            path.append(name)
    literal = re.findall(r"\bA(?:\s*[-–→]\s*[AB]){2,}\b", text)
    visits = max([len(path), *(len(re.findall("[AB]", group)) for group in literal)])
    return max(2, visits - 1) if visits >= 2 else 0


def needs_profiles(text):
    """Routing hint only. Neither source names nor project names select a guest."""
    return bool(account_switches(text) or re.search(
        r"\b(?:(?:second|different|another|two|other|separate|multiple|distinct|each)"
        r"(?: (?:fresh|local|windows|standard|os)){0,3} (?:users?|accounts?|profiles?)"
        r"|(?:multi|per|cross)[ -]user|switch (?:users|accounts)|user isolation"
        r"|(?:user|account|profile)s? (?:isolation|[ab]\b.*\b(?:user|account|profile) [ab]))\b",
        " ".join(text.split()), re.I))


def needs_companion(contract, rows=None):
    """Match the guest to observation capabilities, separately from account journeys."""
    project = contract["project"]
    if (project.get("mode") != "new" or project.get("qa_policy") != "verification_required"
            or contract["authority"].get("local_execution") is not True):
        return False
    if rows is None:
        from supervisor.project_contract import required_criteria
        rows = required_criteria(contract)
    if {r["target"]["platform"] for r in rows} != {"windows"}:
        return False
    # Only the enrolled companion can report a measured space count, guest
    # firewall/network state and installation baselines. These are also
    # useful in one session. They do not imply any requested user switches.
    for row in rows:
        if row["target"].get("capability") != "native":
            continue
        text = " ".join(row["expected"].split())
        if needs_profiles(text) or re.search(
                r"\b(?:(?:spaces?|white[ -]?space)[ -]only|only (?:ascii )?(?:spaces?|white[ -]?space)"
                r"|(?:one|two|three|several|multiple|\d+) (?:ascii )?spaces"
                r"|offline|firewall|uninstall (?:keys|registrations)|installer events"
                r"|(?:no|without|requires? no|does not require)\b[^.!?\n]{0,96}"
                r"\b(?:network(?:ing)?|install(?:ing|er|ation)?|internet))\b", text, re.I):
            return True
    return False


def machine_dir(root):
    """Share resources between local control anchors, never between OS identities."""
    root = Path(root).resolve()
    base = root.parent.parent if root.parent.name == "projects" else root
    return base / "infrastructure"


def machine_selection(root):
    return machine_dir(root) / "selection.json"


def selection_path(root):
    agency = Path(root) / "agency"
    progress = agency / "onboarding.json"
    if progress.is_file():
        state = json.loads(progress.read_text(encoding="utf-8-sig"))
        binding = state.get("native_resource_binding")
        if binding:
            identity = binding.get("identity", "")
            if not re.fullmatch(r"[0-9a-f]{64}", identity):
                raise ValueError("Invalid native resource binding identity")
            return agency / "native-resource-bindings" / identity / "install.json"
    legacy = agency / "native-qa-install.json"
    if legacy.is_file() and not json.loads(legacy.read_text(encoding="utf-8-sig")).get("use_machine"):
        return legacy
    return machine_selection(root)
