"""Resolve the committed native selection without mutating onboarding history."""
import json
from pathlib import Path
import re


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
