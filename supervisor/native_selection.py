"""Resolve the committed native selection without mutating onboarding history."""
import json
from pathlib import Path
import re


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
    return agency / "native-qa-install.json"
